"""One host-granted operation on a frozen read-only Wiki."""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

from .files import directory_lock
from .protocol import failure, request_id, strict_json, valid_id
from .release import WIKI, active_entry, check_plain, verify_installed
from .storage import child, directory_id
from .wiki_paths import check_local, wiki_state

_MANIFEST_KEYS = {"synthetic", "task", "receiver", "alias", "source", "snapshot", "pages"}
_SYNTHETIC_PAGE_KEYS = {"id", "slug", "title", "content_hash"}
_REAL_PAGE_KEYS = {"id", "slug", "title", "content_hash", "body_sha256"}
_REAL_TITLE_PATH_RE = re.compile(r"(?i)(?:(?<![a-z])[a-z]:/|/(?:Users|home|root)/|~/|\.\./|/\.\.|^/)")
_SYNTHETIC_BODY_PATH_RE = re.compile(r"(?i)(?<![a-z])[a-z]:[\\/]|/(Users|home|root)/|~[/\\]|\\\\")


def denied(uid, *, unresolved=False):
    if unresolved:
        return failure("Wiki 临时数据清理未确认。已停止查询，请核对残留并销毁本次隔离会话。",
                       run_id=uid, stage="wiki")
    return failure("未能核对 Wiki 临时安装、项目、授权或快照。请停止查询并核对清理情况。",
                   run_id=uid, stage="wiki")


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _load(path):
    data = path.read_bytes()
    return strict_json(data.decode("utf-8")), hashlib.sha256(data).hexdigest()


def _overlaps(a: Path, b: Path) -> bool:
    return a.is_relative_to(b) or b.is_relative_to(a)


def _plain_dir(path: Path, *, required: bool = True) -> Path:
    check_local(path)
    if not path.is_absolute() or path.resolve() != path:
        raise ValueError("directory must be absolute and canonical")
    try:
        check_plain(path)
    except FileNotFoundError:
        if required:
            raise ValueError("directory does not exist") from None
        return path
    if not path.is_dir():
        raise ValueError("expected a directory")
    directory_id(path)
    return path


def _env_dir(name: str, *, canonical: bool = False):
    raw = os.environ.get(name)
    if not raw:
        return None
    path = Path(raw)
    if not path.is_absolute():
        raise ValueError(f"{name} must be absolute")
    check_local(path)
    resolved = path.resolve()
    if canonical and resolved != path:
        raise ValueError(f"{name} must be canonical")
    return resolved


def validate_page(page: dict, *, synthetic: bool) -> dict:
    if type(synthetic) is not bool or not isinstance(page, dict):
        raise ValueError("invalid page")
    expected_keys = _SYNTHETIC_PAGE_KEYS if synthetic else _REAL_PAGE_KEYS
    if set(page) != expected_keys:
        raise ValueError("invalid page keys")
    if type(page["id"]) is not int or page["id"] <= 0:
        raise ValueError("invalid page id")
    str_keys = ("slug", "title", "content_hash") if synthetic else ("slug", "title", "content_hash", "body_sha256")
    if not all(isinstance(page[k], str) for k in str_keys):
        raise ValueError("invalid page field type")
    slug, title, content_hash = page["slug"], page["title"], page["content_hash"]
    if not re.fullmatch(r"[0-9a-fA-F]{64}", content_hash):
        raise ValueError("invalid content_hash")
    if synthetic:
        if (not re.fullmatch(r"(?!-)[\w-]+(?:/[\w-]+)*", slug)
                or not re.fullmatch(r"[^\x00-\x1f/\\]{1,160}", title)
                or not title.strip() or not title.isprintable()):
            raise ValueError("invalid synthetic page")
    else:
        if (not re.fullmatch(r"(?!-)[\w-]+(?:/(?!-)[\w-]+)*", slug)
                or not (1 <= len(title) <= 160) or not title.strip() or not title.isprintable()
                or re.search(r"[\x00-\x1f\x7f\\]", title)
                or _REAL_TITLE_PATH_RE.search(title)
                or _REAL_TITLE_PATH_RE.search(title.lstrip())
                or not re.fullmatch(r"[0-9a-f]{64}", page["body_sha256"])):
            raise ValueError("invalid real page")
    return page


def validate_manifest_data(manifest: dict) -> dict:
    if (not isinstance(manifest, dict)
            or set(manifest) != _MANIFEST_KEYS
            or type(manifest["synthetic"]) is not bool
            or manifest["receiver"] != "codex"
            or not all(isinstance(manifest[k], str) for k in ("task", "alias", "source", "snapshot"))
            or not re.fullmatch(r"[\w][\w-]{0,63}", manifest["alias"])
            or manifest["source"] == "default"
            or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", manifest["source"])
            or not re.fullmatch(r"[0-9a-f]{64}", manifest["snapshot"])
            or not isinstance(manifest["pages"], list) or not manifest["pages"]):
        raise ValueError("invalid manifest")
    valid_id(manifest["task"])
    ids, slugs = set(), set()
    synthetic = manifest["synthetic"]
    for page in manifest["pages"]:
        validate_page(page, synthetic=synthetic)
        if page["id"] in ids or page["slug"] in slugs:
            raise ValueError("duplicate page id or slug")
        ids.add(page["id"])
        slugs.add(page["slug"])
    return manifest


def _manifest(session):
    path = child(session, "manifest.json")
    try:
        if not path.is_file():
            raise ValueError("missing manifest.json")
        manifest, digest = _load(path)
    except FileNotFoundError:
        raise ValueError("missing manifest.json") from None
    validate_manifest_data(manifest)
    return manifest, digest


def lab_binding(root, config, state, physical):
    session = Path(config.get("wiki_session", ""))
    lab = session.parent
    temp = Path(tempfile.gettempdir()).resolve()
    project = Path(config["project"])
    profile = Path(config["home"])
    paths = (session, project, profile, state)
    if ("memory_dir" in config or lab == temp or not lab.is_relative_to(temp) or len(set(paths)) != 4
            or any(p.parent != lab or p.resolve() != p or p.is_relative_to(root)
                   or root.is_relative_to(p) for p in paths)
            or physical != profile / ".codex" / "skills"):
        raise ValueError("use a separate temporary Codex lab")
    manifest, digest = _manifest(session)
    if manifest["synthetic"] is not True:
        raise ValueError("lab binding requires synthetic manifest")
    return dict(session=str(session), session_id=directory_id(session), project=str(project),
                project_id=directory_id(project), manifest=digest, synthetic=True)


def real_binding(root, config, state, physical):
    if "memory_dir" in config or os.environ.get("EXOCORTEX_TEST_MODE"):
        raise ValueError("real wiki rejects memory_dir and EXOCORTEX_TEST_MODE")
    raw_session = config.get("wiki_session", "")
    raw_project = config.get("project", "")
    raw_profile = config.get("home", "")
    if not all(isinstance(v, str) and v for v in (raw_session, raw_project, raw_profile)):
        raise ValueError("missing wiki_session, project or home")
    root = _plain_dir(Path(root), required=True)
    session = _plain_dir(Path(raw_session), required=True)
    project = _plain_dir(Path(raw_project), required=True)
    profile = _plain_dir(Path(raw_profile), required=True)
    state = _plain_dir(Path(state), required=False)
    physical = _plain_dir(Path(physical), required=False)
    if physical.parent.exists():
        _plain_dir(physical.parent, required=False)

    allowed = {profile / ".codex" / "skills", project / ".codex" / "skills"}
    codex_home = None
    if "codex_home" in config:
        raw_codex_home = config["codex_home"]
        if not isinstance(raw_codex_home, str) or not raw_codex_home:
            raise ValueError("invalid codex_home")
        codex_home = _plain_dir(Path(raw_codex_home), required=False)
        if (codex_home in (profile, project) or profile.is_relative_to(codex_home)
                or any(_overlaps(codex_home, other) for other in (root, session, project, state))):
            raise ValueError("codex_home must not overlap profile, project, root, session or state")
        allowed.add(codex_home / "skills")

    if physical not in allowed:
        raise ValueError("real wiki requires a Codex-exclusive skills directory")

    if (session == profile or project == profile or session == project
            or profile.is_relative_to(session) or profile.is_relative_to(project)):
        raise ValueError("session, project and home must be distinct")

    env_snap = _env_dir("EXO_WIKI_SNAPSHOTS")
    env_mem = _env_dir("EXOCORTEX_MEMORY_DIR")

    session_disjoint = [project, root, state, physical]
    if codex_home is not None:
        session_disjoint.append(codex_home)
    if env_snap is not None:
        session_disjoint.append(env_snap)
    if env_mem is not None:
        session_disjoint.append(env_mem)
    if any(_overlaps(session, other) for other in session_disjoint):
        raise ValueError("wiki_session overlaps another directory")

    if _overlaps(project, session) or _overlaps(project, state):
        raise ValueError("project overlaps session or state")
    if physical != project / ".codex" / "skills" and _overlaps(physical, project):
        raise ValueError("skills directory overlaps project")
    if any(_overlaps(physical, other) for other in (session, state, root / "skills", root / "tools")):
        raise ValueError("skills directory overlaps session, state or authoring directories")
    if env_snap is not None and env_mem is not None and _overlaps(env_snap, env_mem):
        raise ValueError("EXOCORTEX_MEMORY_DIR overlaps EXO_WIKI_SNAPSHOTS")

    manifest, digest = _manifest(session)
    if manifest["synthetic"] is not False:
        raise ValueError("real binding requires synthetic: false manifest")
    return dict(session=str(session), session_id=directory_id(session), project=str(project),
                project_id=directory_id(project), manifest=digest, synthetic=False)


def wiki_binding(root, config, state, physical):
    raw_session = config.get("wiki_session", "")
    if not isinstance(raw_session, str) or not raw_session:
        raise ValueError("wiki_session is required")
    session = _plain_dir(Path(raw_session), required=True)
    manifest, _ = _manifest(session)
    if manifest["synthetic"] is True:
        return lab_binding(root, config, state, physical)
    return real_binding(root, config, state, physical)


def _authorize(root, folder, argv, cwd, *, starting=False):
    uid = request_id(argv)
    if Path(os.environ["EXOCORTEX_HOME"]) != root:
        raise ValueError()
    check_local(folder)
    state = wiki_state(root)
    installed = verify_installed(root, WIKI, folder)
    entry = active_entry(state, folder)
    pin = entry["wiki"]
    session = Path(os.environ["EXOCORTEX_WIKI_SESSION"])
    check_local(session)
    if (str(session) != pin["session"] or session.resolve() != session
            or directory_id(session) != pin["session_id"] or str(cwd) != pin["project"]
            or directory_id(cwd) != pin["project_id"]):
        raise ValueError()
    manifest, digest = _manifest(session)
    if (digest != pin["manifest"] or os.environ["EXOCORTEX_WIKI_TASK"] != manifest["task"]
            or os.environ["EXOCORTEX_WIKI_RECEIVER"] != manifest["receiver"]):
        raise ValueError()
    if manifest["synthetic"] is True:
        if pin.get("synthetic", True) is not True or os.environ.get("EXOCORTEX_MEMORY_DIR"):
            raise ValueError()
    else:
        if pin.get("synthetic") is not False or os.environ.get("EXOCORTEX_TEST_MODE"):
            raise ValueError()
        snap = _env_dir("EXO_WIKI_SNAPSHOTS")
        if snap is not None and _overlaps(snap, session):
            raise ValueError()
        mem = _env_dir("EXOCORTEX_MEMORY_DIR", canonical=True)
        if mem is not None:
            try:
                check_plain(mem)
            except FileNotFoundError:
                pass
            if _overlaps(mem, session) or (snap is not None and _overlaps(mem, snap)):
                raise ValueError()
    grant, token = _load(child(session, "grant.json"))
    rid = valid_id(entry["release_id"])
    alias = manifest["alias"]
    expected = dict(release_id=rid, task=manifest["task"], receiver="codex", run_id=uid, alias=alias)
    if (token != os.environ["EXOCORTEX_WIKI_GRANT"] or len(argv) != 6
            or argv[:4] != ["--run-id", uid, "--alias", alias]):
        raise ValueError()
    option, value = argv[-2:]
    if (option == "--query" and value.strip() == value and value.isprintable()
            and re.fullmatch(r"(?!-)[^/\\:]{1,256}", value)):
        expected.update(query=value)
    elif option == "--select" and value in ("1", "2", "3", "4", "5"):
        expected.update(select=int(value), search_run_id=valid_id(grant["search_run_id"]))
    else:
        raise ValueError()
    if _digest(grant) != _digest(expected):
        raise ValueError()
    installed["skill_source"] = rid
    records = child(state, "releases", rid)
    page = _selection(records, grant, manifest["pages"], starting) if "select" in grant else None
    return manifest, grant, installed, records, page, session


def _selection(records, grant, pages, starting):
    search = grant["search_run_id"]
    record, digest = _load(child(records, search))
    marker = search + ".ok" if starting else grant["run_id"] + ".used"
    if child(records, marker).read_text("ascii") != digest:
        raise ValueError()
    number = grant["select"]
    choices = record["choices"]
    if number > len(choices):
        raise ValueError()
    for page in pages:
        if _digest([grant["release_id"], search, number, page["id"]]) == choices[number - 1]:
            return page
    raise ValueError()


def execute(root, argv):
    uid = None
    try:
        uid = request_id(argv)
        folder = Path(os.environ["EXOCORTEX_SKILL_SOURCE"])
        authority = _authorize(root, folder, argv, Path.cwd(), starting=True)
        manifest, grant, installed, records, page, session = authority
        pages = manifest["pages"]
        result = dict(alias=grant["alias"])
        choices = []
        from .wiki_runtime import invoke
        with child(records, uid).open("x", encoding="ascii") as pending:
            if page is None:
                action, value = "search", grant["query"]
            else:
                action, value = "read", page["id"]
                child(records, grant["search_run_id"] + ".ok").rename(child(records, uid + ".used"))
            # Only a normal return confirms cleanup. A killed worker leaves the session blocked.
            inflight = child(session, "wiki.inflight")
            try:
                state = records.parent.parent
                with directory_lock(state):
                    if active_entry(state, folder)["release_id"] != grant["release_id"]:
                        raise ValueError()
                    with inflight.open("x", encoding="ascii") as marker:
                        json.dump(dict(state_id=directory_id(state), release_id=grant["release_id"]), marker)
                response = invoke(manifest["snapshot"], manifest["source"], pages, action, value)
                inflight.unlink()
            except (Exception, KeyboardInterrupt):
                return denied(uid, unresolved=True)
            if action == "search":
                ids = response
                approved = {p["id"]: p["title"] for p in pages}
                if (type(ids) is not list or len(ids) > 6
                        or any(type(i) is not int or i not in approved for i in ids)):
                    raise ValueError()
                ids = list(dict.fromkeys(ids))
                items = []
                for n, page_id in enumerate(ids[:5], 1):
                    items.append(dict(number=n, title=approved[page_id]))
                    choices.append(_digest([grant["release_id"], uid, n, page_id]))
                result.update(items=items, more=True if len(ids) > 5 else "unknown")
            else:
                body = response
                if not manifest["synthetic"]:
                    if (type(response) is not dict
                            or set(response) != {"source_id", "id", "slug", "resolved_slug", "content_hash", "body"}
                            or response["source_id"] != manifest["source"]
                            or type(response["id"]) is not int or response["id"] != page["id"]
                            or response["slug"] != page["slug"] or response["resolved_slug"] is not None
                            or response["content_hash"] != page["content_hash"]):
                        raise ValueError()
                    body = response["body"]
                if type(body) is not str or not body.strip():
                    raise ValueError()
                if manifest["synthetic"] is True:
                    if _SYNTHETIC_BODY_PATH_RE.search(body):
                        raise ValueError()
                else:
                    if hashlib.sha256(body.encode("utf-8")).hexdigest() != page["body_sha256"]:
                        raise ValueError()
                result.update(number=grant["select"], title=page["title"], snapshot=manifest["snapshot"],
                              content_hash=page["content_hash"], body=body)
            if _authorize(root, folder, argv, Path.cwd()) != authority:
                raise ValueError()
            msg = dict(run_id=uid, status="ok", exit_code=0, output=None, checks={"read_only": True},
                       reason=None, effective_args=dict(tool=WIKI, action=action), applied_records=[],
                       result=result, **installed)
            json.dump(dict(receipt=_digest([grant, msg, choices]), choices=choices), pending)
        return msg
    except (Exception, KeyboardInterrupt):
        return denied(uid)


def check_receipt(msg, installation, argv, root, cwd):
    uid = msg["run_id"]
    if msg == denied(uid) or msg == denied(uid, unresolved=True):
        return ()
    folder = Path(installation["skill_source"])
    _, grant, installed, records, _, _ = _authorize(root, folder, argv, cwd)
    if (installation != dict(installed, skill_source=str(folder)) or uid != grant["run_id"]
            or msg["exit_code"] != 0 or msg["effective_args"] != dict(
                tool=WIKI, action="search" if "query" in grant else "read")):
        raise ValueError()
    # The worker commits only a digest of the exact response and opaque per-position bindings.
    record, digest = _load(child(records, uid))
    if record["receipt"] != _digest([grant, msg, record["choices"]]):
        raise ValueError()
    child(records, uid + ".checked").touch(exist_ok=False)
    return records, digest
