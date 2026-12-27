"""One private mount, PID and network namespace per call."""
import hashlib
import json
import os
import re
import socket
import tarfile
from pathlib import Path
import selectors
import shutil
import subprocess
import sys

BINARY = "/opt/gbrain"
DIGEST = "e14f21dd9a05c7e885fc06c755af2380ba2819afa898cfd12b5aaa2a2b94357c"


def isolate(binary, archive, lab):
    def mount(*args):
        subprocess.run(["/usr/bin/mount", *args], check=True)

    if os.getpid() != 1:
        raise ValueError
    mount("-t", "tmpfs", "-o", "mode=755,size=1536M", "tmpfs", "/tmp")
    os.chdir("/tmp")
    for name in ("etc", "dev/shm", "proc", "home/lab", "tmp", "opt"):
        Path(name).mkdir(parents=True)
    for name in ("usr/bin", "usr/lib/x86_64-linux-gnu", "usr/lib/python3.12",
                 "usr/lib/python3", "usr/lib/git-core", "usr/lib/locale", "usr/lib64",
                 "usr/share", "dev/null", "dev/random", "dev/urandom", "dev/zero"):
        if name.startswith("dev/"):
            Path(name).touch()
        else:
            Path(name).mkdir(parents=True)
        mount("--bind", "/" + name, name)
        mount("-o", "remount,bind,ro", name)
    for name in ("bin", "lib", "lib64"):
        os.symlink("usr/" + name, name)
    mount("-t", "proc", "proc", "proc")
    Path("etc/passwd").write_text("lab:x:0:0:lab:/home/lab:/bin/bash\n")
    with open(binary, "rb") as src, open("opt/gbrain", "xb") as dst:
        shutil.copyfileobj(src, dst, 4 * 1024 * 1024)
    with open("opt/gbrain", "rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != DIGEST:
            raise ValueError
    os.chmod("opt/gbrain", 0o555)
    shutil.copyfile(__file__, "opt/wiki_guest.py")
    if lab == "@build":
        if archive == "-":
            raise ValueError
        fd = os.open(archive, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        if fd != 3:
            os.dup2(fd, 3)
            os.close(fd)
        os.set_inheritable(3, True)
        Path("opt/build.mode").write_text("1", encoding="ascii")
    elif lab != "-":
        shutil.copyfile(lab, "opt/wiki_lab.py")
        if Path(archive).exists():
            shutil.copyfile(archive, "opt/archive")
        else:
            fd = os.open(archive, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            if fd != 3:
                os.dup2(fd, 3)
                os.close(fd)
            os.set_inheritable(3, True)
    else:
        shutil.copyfile(archive, "opt/archive")
    os.chroot("/tmp")
    os.chdir("/home/lab")
    os.execve("/usr/bin/setpriv", ["setpriv", "--bounding-set=-all", "--no-new-privs",
              "/usr/bin/python3", "-IB", "/opt/wiki_guest.py"],
              dict(PATH="/usr/bin:/bin", HOME="/home/lab", TMPDIR="/tmp",
                   LC_ALL="C.UTF-8", GBRAIN_SKIP_STARTUP_HOOKS="1", GBRAIN_NO_AUTOPILOT_INSTALL="1"))


def cli(*args, data=b""):
    limit = 2 * 1024 * 1024
    seconds = "120" if args[0] == "init" else "30"
    cmd = ["/usr/bin/timeout", "-k", "1", seconds, BINARY, *args]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as proc, selectors.DefaultSelector() as streams:
        proc.stdin.write(data)
        proc.stdin.close()
        output, diagnostics = bytearray(), bytearray()
        streams.register(proc.stdout, selectors.EVENT_READ, output)
        streams.register(proc.stderr, selectors.EVENT_READ, diagnostics)
        while streams.get_map():
            for key, _ in streams.select():
                block = os.read(key.fd, 65536)
                if not block:
                    streams.unregister(key.fd)
                key.data.extend(block)
                if len(key.data) > limit:
                    proc.kill()
                    raise ValueError
        if proc.wait():
            raise ValueError
        return output, diagnostics


def _json(data):
    # The isolated guest has no checkout or protocol module.
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError
        return result

    def invalid(_):
        raise ValueError

    return json.loads(data.decode("utf-8"), object_pairs_hook=unique, parse_constant=invalid)


def parse_search(output, diagnostics):
    if re.search(rb"projection_pending|degraded|partial", diagnostics, re.I):
        raise ValueError
    rows = _json(output)
    if type(rows) is not list:
        raise ValueError
    return rows


def checked(*args):
    output, diagnostics = cli(*args)
    if args[0] == "search":
        return parse_search(output, diagnostics)
    return _json(output)


def candidates(rows, source, pages):
    found = []
    for row in rows:
        if any(row.get(flag) for flag in ("degraded", "partial", "projection_pending")):
            raise ValueError
        key = row["page_id"]
        if (type(key) is not int or row["source_id"] != source
                or row["slug"] != pages[key]["slug"] or row["title"] != pages[key]["title"]):
            raise ValueError
        if key not in found and len(found) < 6:
            found.append(key)
    return found


def body(row, source, page):
    if (type(row["id"]) is not int or row["source_id"] != source
            or row["id"] != page["id"] or row["slug"] != page["slug"]
            or row.get("resolved_slug") is not None
            or not re.fullmatch("[0-9a-fA-F]{64}", row["content_hash"])
            or row["content_hash"] != page["content_hash"]
            or not isinstance(row["compiled_truth"], str) or not row["compiled_truth"].strip()):
        raise ValueError
    if "body_sha256" in page:
        expected_body = page["body_sha256"]
        if (not isinstance(expected_body, str)
                or not re.fullmatch("[0-9a-f]{64}", expected_body)
                or hashlib.sha256(row["compiled_truth"].encode("utf-8")).hexdigest() != expected_body):
            raise ValueError
    return row["compiled_truth"]


def build_archive(payload):
    if (os.getpid() != 1 or Path("/mnt").exists() or Path("/root").exists()
            or Path(".gbrain").exists()):
        raise ValueError
    if hasattr(socket, "if_nameindex") and socket.if_nameindex() != [(1, "lo")]:
        raise ValueError
    if not isinstance(payload, dict) or set(payload) != {"source", "pages"}:
        raise ValueError
    source = payload["source"]
    staged_pages = payload["pages"]
    if (not isinstance(source, str) or source == "default"
            or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", source)
            or not isinstance(staged_pages, list) or not staged_pages or len(staged_pages) > 100):
        raise ValueError
    seen_slugs = set()
    normalized = []
    for item in staged_pages:
        if not isinstance(item, dict) or set(item) != {"slug", "content"}:
            raise ValueError
        slug, content = item["slug"], item["content"]
        if (not isinstance(slug, str)
                or not re.fullmatch(r"(?!-)[\w-]+(?:/(?!-)[\w-]+)*", slug)
                or slug in seen_slugs
                or not isinstance(content, str) or not content.strip()):
            raise ValueError
        raw = content.encode("utf-8")
        if len(raw) > 512 * 1024 or b"\x00" in raw:
            raise ValueError
        seen_slugs.add(slug)
        normalized.append((slug, raw))
    cli("init", "--pglite", "--no-embedding", "--non-interactive", "--no-git", "--db-only")
    Path(source).mkdir()
    cli("sources", "add", source, "--path", str(Path(source).absolute()), "--federated")
    built_pages = []
    seen_ids = set()
    for slug, raw in normalized:
        cli("put", slug, "--source-id", source, data=raw)
        row = checked("get", slug, "--source-id", source, "--json")
        if (not isinstance(row, dict)
                or type(row.get("id")) is not int or row["id"] <= 0 or row["id"] in seen_ids
                or row.get("source_id") != source
                or row.get("slug") != slug
                or row.get("resolved_slug") is not None
                or not isinstance(row.get("title"), str) or not row["title"].strip()
                or not isinstance(row.get("content_hash"), str)
                or not re.fullmatch("[0-9a-fA-F]{64}", row["content_hash"])
                or not isinstance(row.get("compiled_truth"), str) or not row["compiled_truth"].strip()):
            raise ValueError
        seen_ids.add(row["id"])
        body_sha256 = hashlib.sha256(row["compiled_truth"].encode("utf-8")).hexdigest()
        built_pages.append({
            "id": row["id"],
            "slug": row["slug"],
            "title": row["title"],
            "content_hash": row["content_hash"],
            "body_sha256": body_sha256,
        })
    Path("manifest").write_text(json.dumps([source, built_pages]), encoding="utf-8")
    with os.fdopen(3, "wb") as stream, tarfile.open(fileobj=stream, mode="w:gz", compresslevel=1) as tar:
        for name in ("manifest", ".gbrain/config.json", ".gbrain/brain.pglite", ".gbrain/migrations"):
            tar.add(name)
    return built_pages


def lookup(snapshot, source, pages, action, value):
    archive = Path("/opt/archive")
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != snapshot:
            raise ValueError
    with tarfile.open(archive) as tar:
        tar.extractall(filter="data")
    if _json(Path("manifest").read_bytes()) != [source, pages]:
        raise ValueError
    index = {page["id"]: page for page in pages}
    if action == "search":
        rows = checked("search", value, "--source-id", source, "--match", "keyword", "--json")
        return candidates(rows, source, index)
    if action == "read":
        page = index[value]
        row = checked("get", page["slug"], "--source-id", source, "--json")
        text = body(row, source, page)
        if "body_sha256" not in page:
            return text
        return dict(source_id=row["source_id"], id=row["id"], slug=row["slug"],
                    resolved_slug=row.get("resolved_slug"), content_hash=row["content_hash"], body=text)
    raise ValueError


if __name__ == "__main__":
    try:
        if len(sys.argv) > 1:
            isolate(*sys.argv[1:])
        if os.getpid() != 1 or Path(__file__) != Path("/opt/wiki_guest.py"):
            raise ValueError
        if Path("/opt/build.mode").exists():
            result = build_archive(json.load(sys.stdin))
        elif Path("/opt/wiki_lab.py").exists():
            import runpy
            result = runpy.run_path("/opt/wiki_lab.py")["guest"](json.load(sys.stdin))
        else:
            result = lookup(*json.load(sys.stdin))
        print(json.dumps(result))
    except Exception:
        sys.exit(1)
