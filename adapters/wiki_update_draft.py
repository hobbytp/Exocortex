"""Read-only note export and content checks for the maintainer's offline Wiki CLI."""
from collections import Counter
from contextlib import contextmanager
from datetime import date, datetime
import json
import os
from pathlib import Path
import re
import unicodedata
from urllib.parse import unquote

from adapters import wiki_version_files as files
from adapters.wiki_github_remote import EXTRA_TOKEN_RE
from adapters.wiki_version_files import ROOT, Refused
from exo import history, storage, wiki_snapshot as wiki, worktree
from exo.files import directory_lock
from exo.protocol import strict_json
from exo.scope import MemoryProblem, Scope, Store
from exo.wiki_paths import check_local, wiki_state


FIELDS = ("title", "source_kind", "source_basis", "revision_rationale", "limitations",
          "reviewed_at", "revision")
NOTE_FIELDS = ("source_scope", "export_scope_note")
SCOPES = ("project", "personal", "shared")
EXPORT_NOTE = ("仅导出用户选定的当前有效笔记，不包含已替代或撤回历史、工具偏好、项目绑定与反馈事件，"
               "无法从本导出恢复完整修订与反馈历史。")
CHECKS = (
    ("private_key", wiki._PRIVATE_KEY_RE),
    ("credential", wiki._CREDENTIAL_ASSIGN_RE),
    ("credential", wiki._CREDENTIAL_TOKEN_RE),
    ("credential", EXTRA_TOKEN_RE),
    ("credential", re.compile(r"_(?:github_pat_[A-Za-z0-9_]{20,}|gh[pousr]_[A-Za-z0-9]{20,})")),
    ("credential", re.compile(
        r"""(?i)(?<![A-Za-z0-9_])authorization["']?\s*[:=]\s*["']?(?:bearer|basic|token)\s+[^\s"']{8,}"""
    )),
    ("credential", re.compile(
        r"""(?i)(?<![A-Za-z0-9_])(?:(?:[a-z0-9]+[_-])*token|client[_-]?secret|private[_-]?key)"""
        r"""["']?\s*[:=]\s*["']?[^\s"']{8,}"""
    )),
    ("url_userinfo", files.URL_USERINFO),
    ("internal_marker", re.compile(r"(?i)(?:EXOCORTEX_(?!note\b)|EXO_(?:TEST|INTERNAL|WIKI_|GBRAIN|GITHUB)|"
                                   r"INTERNAL[_-](?:ONLY|TEST|MARKER)|(?:project_id|record_id|replaces)[\"']?\s*[:=])")),
    ("unsupported", files.UNSUPPORTED),
    ("unsupported", re.compile(r"(?<!\!)\[\[[^\r\n]+?\]\]")),
    ("html", re.compile(r"<!--|<!DOCTYPE|</?[a-zA-Z][\w:-]*(?:\s[^<>]*|/?)>")),
)
_WSL_UNC_RE = re.compile(r"^(?:\\{2}|/{2})wsl(?:\.localhost|\$)[\\/]([^\\/]+)(?:[\\/](.+))?$", re.IGNORECASE)


def _wsl_parts(path):
    match = _WSL_UNC_RE.match(str(path))
    if not match:
        return None
    distro = match.group(1)
    rest = [seg for seg in re.split(r"[\\/]+", match.group(2) or "") if seg]
    return distro, rest


def _isolation_key(path):
    path = Path(path)
    if os.name == "nt":
        wsl = _wsl_parts(path)
        if wsl is not None:
            distro, rest = wsl
            return Path(rf"\\wsl.localhost\{distro.casefold()}", *rest)
    return path


def isolated(*paths):
    protected = [_isolation_key(ROOT), _isolation_key(Path.home() / ".gbrain")]
    for key in ("EXOCORTEX_STATE_DIR", "EXOCORTEX_MEMORY_DIR", "EXO_WIKI_SNAPSHOTS",
                "GBRAIN_HOME", "GBRAIN_DIR", "EXOCORTEX_HOME"):
        if os.environ.get(key):
            protected.append(_isolation_key(Path(os.environ[key]).absolute()))
    for raw in paths:
        path = _isolation_key(raw)
        if any(path.is_relative_to(other) or other.is_relative_to(path) for other in protected):
            raise Refused("overlap")
        protected.append(path)


def _revision(value):
    if not re.fullmatch("[1-9][0-9]*", value):
        raise Refused("invalid_provenance")
    try:
        return int(value)
    except ValueError:
        raise Refused("invalid_provenance") from None


def _split_with_head(raw, *, existing=False):
    try:
        text = raw.decode("utf-8-sig").replace("\r\n", "\n")
    except UnicodeError:
        raise Refused("blocked", issues=[dict(location="page", code="invalid_utf8", count=1)]) from None
    if not text.startswith("---\n"):
        return {}, text, ""
    head, delimiter, body = text[4:].partition("\n---\n")
    if not delimiter or "\r" in head:
        raise Refused("invalid_provenance")
    fields = {}
    for line in head.split("\n"):
        key, sep, value = line.partition(":")
        if existing and key not in ("title", "source_basis", "revision"):
            continue
        if (not sep or key in fields or key not in (*FIELDS, *NOTE_FIELDS, "tags")
                or not value.startswith(" ")):
            raise Refused("invalid_provenance")
        value = value.strip()
        if key == "revision":
            value = _revision(value)
        elif key == "tags" or value.startswith('"'):
            try:
                value = json.loads(value)
            except (ValueError, RecursionError):
                raise Refused("invalid_provenance") from None
        elif (not value or value[0] in "-?:,[]{}#&*!|>'%@\x60" or ": " in value or " #" in value):
            raise Refused("invalid_provenance")
        fields[key] = value
    return fields, body, head


def _split(raw, *, existing=False):
    fields, body, _ = _split_with_head(raw, existing=existing)
    return fields, body


def _raw_frontmatter_text(head):
    parts = [head]
    for line in head.split("\n"):
        _, sep, value = line.partition(":")
        value = value.strip()
        if sep and value.startswith('"'):
            try:
                decoded = json.loads(value)
            except (ValueError, RecursionError):
                continue
            if isinstance(decoded, str):
                parts.append(decoded)
    return "\n".join(parts)


def _validate(fields, body):
    note = fields.get("source_kind") == "exocortex_note"
    required = (*FIELDS, *NOTE_FIELDS) if note else FIELDS
    missing = [k for k in required if k not in fields or fields[k] == ""]
    if missing:
        raise Refused("missing_provenance", fields=missing)
    if note:
        if fields["source_scope"] not in SCOPES or fields["export_scope_note"] != EXPORT_NOTE:
            raise Refused("invalid_provenance")
    elif fields["source_kind"] != "maintainer_draft" or any(k in fields for k in NOTE_FIELDS):
        raise Refused("invalid_provenance")
    tags = fields.get("tags", [])
    if not isinstance(tags, list) or len(tags) > 10 or not body.strip() or "\x00" in body:
        raise Refused("invalid_provenance")
    for value in [*(fields[k] for k in required if k not in ("revision", "title")), *tags]:
        if not isinstance(value, str) or not value.strip() or not value.isprintable():
            raise Refused("invalid_provenance")
    reviewed = fields["reviewed_at"]
    try:
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", reviewed):
            date.fromisoformat(reviewed)
        elif not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?"
                              r"(Z|[+-][0-9]{2}:[0-5][0-9])", reviewed) or not datetime.fromisoformat(reviewed).tzinfo:
            raise ValueError
    except ValueError:
        raise Refused("invalid_provenance") from None


def _matchers(sensitive):
    roots = [ROOT, *sensitive]
    for key in ("EXOCORTEX_HOME", "EXOCORTEX_MEMORY_DIR", "EXOCORTEX_STATE_DIR",
                "EXO_WIKI_SNAPSHOTS", "EXO_GBRAIN_BIN", "GBRAIN_DIR", "GBRAIN_HOME"):
        if os.environ.get(key):
            roots.append(Path(os.environ[key]))
    extra = []
    seen = set()
    sep = r"(?:\\{1,2}|/)"
    for root in list(roots):
        wsl = _wsl_parts(root)
        if wsl is not None:
            distro, rest = wsl
            if rest:
                roots.append("/" + "/".join(rest))
                pat = (
                    r"(?<![\\/])(?:\\{2,4}|/{2})wsl(?:\.localhost|\$)"
                    + sep + re.escape(distro)
                    + sep + sep.join(re.escape(seg) for seg in rest)
                    + r"(?=$|[^A-Za-z0-9_])"
                )
                if pat.casefold() not in seen:
                    seen.add(pat.casefold())
                    extra.append(("sensitive_root", re.compile(pat, re.IGNORECASE)))
    return wiki._sensitive_path_matchers(roots) + extra


def _scan(fields, body, matchers):
    issues = Counter()
    warnings = set()
    for key, value in {**fields, "body": body}.items():
        if key == "revision":
            continue
        if key == "tags":
            value = "\n".join(value)
        text = unicodedata.normalize("NFKC", unquote(value))
        if key == "title" and (not value.strip() or not value.isprintable() or len(value) > 160
                               or wiki._REAL_TITLE_FORBIDDEN.search(text)):
            issues[key, "invalid_title"] += 1
        forms = {value, text}
        for code, pattern in CHECKS:
            issues[key, code] += max(len(pattern.findall(form)) for form in forms)
        if any(pattern.search(form) for _, pattern in matchers for form in forms):
            issues[key, "host_sensitive_path"] += 1
        if wiki._GENERIC_LOCAL_PATH_RE.search(text) or re.search(r"/mnt/[a-zA-Z]/", text):
            warnings.add("generic_local_path")
        if wiki._EXTERNAL_URL_RE.search(text):
            warnings.add("external_url")
    if any(issues.values()):
        raise Refused("blocked", issues=[dict(location=key, code=code, count=n)
                                       for (key, code), n in sorted(issues.items()) if n])
    for match in files.LINK.finditer(body):
        target = wiki._extract_link_target(match[1] or match[2] or "")
        if target.startswith("//"):
            warnings.add("external_url")
        # Only write knows the final base directory and the approved set of relative paths.
        problem = files.reference("draft.md", target, {})
        if problem == "unsafe_link" and ".." in unquote(target).split("/"):
            path = unquote(re.split("[?#]", target, 1)[0])
            if not path.startswith("/") and ":" not in path and "\\" not in path:
                continue
        if problem not in (None, "unapproved"):
            raise Refused("unapproved_link")
    return warnings


class _TestStore(Store):
    # Store.check() writes a permission probe in test mode. Exports only verify the same pinned identity.
    def __init__(self, manifest):
        self.home = ROOT
        self.manifest = manifest
        self.path = Path(os.environ["EXOCORTEX_MEMORY_DIR"])
        self.identity = storage.directory_id(self.path)
        self.check()

    def check(self, create=False):
        expected = strict_json(self.manifest.read_text(encoding="utf-8"))
        if (create or expected != storage.test_identity(ROOT, self.path)
                or storage.directory_id(self.path) != self.identity):
            raise Refused("invalid_scope")
        return self.path


def _store():
    manifest = storage.child(wiki_state(ROOT), "memory-test.json")
    selected = os.environ.get("EXOCORTEX_MEMORY_DIR")
    if selected:
        files.local(Path(selected))
    if manifest.exists() or "EXOCORTEX_TEST_MODE" in os.environ:
        if not selected or os.environ.get("EXOCORTEX_TEST_MODE") != "1" or not manifest.exists():
            raise Refused("invalid_scope")
        return _TestStore(manifest)
    return Store(ROOT)


def _git_path(base, reference):
    path = Path(reference)
    if path.anchor and not path.is_absolute():
        raise Refused("invalid_scope")
    parts = list(path.parts)
    while parts and parts[0] == "..":
        base = base.parent
        parts.pop(0)
    path = base.joinpath(*parts)
    check_local(path)
    return path.resolve(strict=True)


def _common(root):
    # shared_scope(verify=True) shells out to Git. Check the local registration and backlink directly.
    if any(key in os.environ for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_CONFIG_PARAMETERS")):
        raise Refused("invalid_scope")
    marker = storage.child(root, ".git")
    if marker.is_dir():
        common = private = marker
    else:
        prefix, sep, value = marker.read_text(encoding="utf-8").rstrip("\r\n").partition(": ")
        if prefix != "gitdir" or not sep:
            raise Refused("invalid_scope")
        private = _git_path(root, value)
        if private.parent.name != "worktrees":
            raise Refused("invalid_scope")
        backlink = storage.child(private, "gitdir").read_text(encoding="utf-8").rstrip("\r\n")
        if (_git_path(private, backlink) != marker or
                storage.child(private, "commondir").read_text(encoding="utf-8").strip() != "../.."):
            raise Refused("invalid_scope")
        common = private.parent.parent
    if (not storage.child(private, "HEAD").is_file() or not storage.child(common, "HEAD").is_file()
            or not all(storage.child(common, name).is_dir() for name in ("objects", "refs"))):
        raise Refused("invalid_scope")
    return storage.key(common), storage.directory_id(common)


@contextmanager
def _scope(store, args):
    if args.scope == "personal":
        if args.project_root:
            raise Refused("invalid_scope")
        yield Scope(store)
        return
    root = args.project_root
    if not root:
        raise Refused("invalid_scope")
    files.local(root)
    if args.scope == "project":
        yield store.project(root, root=root, required=True, bind=False)
        return
    project = store.current_project(root, root=root)
    digest, identity = _common(root)
    folder = storage.child(store.check(), "shared", digest)
    original = storage.directory_id(folder)
    with directory_lock(folder):
        if (store.current_project(root, root=root) != project or _common(root) != (digest, identity)
                or storage.directory_id(storage.child(store.check(), "shared", digest)) != original):
            raise Refused("invalid_scope")
        data = worktree._members(folder, identity)
        if project.project_id not in data["members"]:
            raise Refused("invalid_scope")
        yield Scope(store, root, data["project_id"], digest)


def _note(args):
    if args.scope not in SCOPES or not args.topic or not args.record_id:
        raise Refused("invalid_scope")
    if args.topic == history.WIDTH:
        raise Refused("tool_preference_forbidden")
    try:
        store = _store()
        if args.out and args.project_root:
            out_key, proj_key = _isolation_key(args.out), _isolation_key(args.project_root)
            if out_key.is_relative_to(proj_key) or proj_key.is_relative_to(out_key):
                raise Refused("overlap")
        with _scope(store, args) as scope:
            current = history.read(scope, history.brief(args.topic, 100)).current()
            if not current or current["id"] != args.record_id:
                raise Refused("note_not_active_or_changed")
            if current["type"] != "note":
                raise Refused("tool_preference_forbidden")
            return current
    except MemoryProblem as exc:
        raise Refused("note_conflict" if "conflicts" in exc.details else "invalid_scope") from None
    except (ValueError, OSError, TypeError, KeyError, RecursionError):
        raise Refused("invalid_scope") from None


def prepare(args):
    if args.from_note == bool(args.from_file):
        raise Refused("invalid_arguments")
    if args.out:
        isolated(args.out)
    report = {}
    sensitive = []
    if args.from_note:
        record = _note(args)
        body = record["value"]
        fields = dict(title=args.topic, source_kind="exocortex_note", source_scope=args.scope, revision=1,
                      export_scope_note=EXPORT_NOTE)
        report["origin_audit"] = dict(scope=args.scope, record_id=record["id"], project_id=record["project_id"])
        report["export_limitations"] = EXPORT_NOTE
        if args.project_root:
            sensitive.append(args.project_root)
    else:
        if any(x is not None for x in (args.scope, args.topic, args.record_id, args.project_root)):
            raise Refused("invalid_arguments")
        path = args.from_file
        files.local(path, source=True)
        isolated(path)
        if files.path_too_long(path):
            raise Refused("path_too_long")
        raw = files.read_local(path.parent, path.name, wiki.MAX_FILE_BYTES)
        if not raw:
            raise Refused("markdown_size")
        fields, body = _split(raw)
        if fields.setdefault("source_kind", "maintainer_draft") != "maintainer_draft":
            raise Refused("invalid_provenance")
    for key in ("title", "source_basis", "revision_rationale", "limitations", "reviewed_at"):
        if getattr(args, key) is not None:
            fields[key] = getattr(args, key)
    if args.tags is not None:
        fields["tags"] = [item.strip() for item in args.tags.split(",")]
    if args.revision is not None:
        fields["revision"] = _revision(args.revision)
    _validate(fields, body)
    if args.from_note:
        # P0 returns the compiled body without front matter.
        body += f'\n\n出处：{fields["source_basis"]}\n'
    warnings = _scan(fields, body, _matchers(sensitive))
    head = "".join(f"{key}: {json.dumps(fields[key], ensure_ascii=False)}\n"
                   for key in (*FIELDS, *NOTE_FIELDS, "tags") if key in fields)
    raw = f"---\n{head}---\n{body}".encode()
    if len(raw) > wiki.MAX_FILE_BYTES:
        raise Refused("markdown_size")
    if args.from_note and any(token and token in raw.decode()
                              for token in (record["id"], record["project_id"], *record["replaces"])):
        raise Refused("blocked", issues=[dict(location="page", code="internal_id", count=1)])
    return raw, dict(report, revision=fields["revision"], warnings=sorted(warnings))


HEADING = re.compile(r"^ {0,3}(#{1,3})[ \t]+(.+)$", re.M)
HAN = r"\u3400-\u9fff\uf900-\ufaff"


def _normalize(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _terms(value):
    text = _normalize(value)
    terms = set(re.findall(fr"[^\W_{HAN}]+", text))
    for word in re.findall(fr"[{HAN}]+", text):
        terms.update(word[i:i+2] for i in range(max(1, len(word) - 1)))
    return terms


def _features(fields, body):
    return dict(title={_normalize(fields["title"])},
                headings={_normalize(title) for _, title in HEADING.findall(body)},
                terms=_terms(body), source_basis=_terms(fields.get("source_basis", "")))


def analyze(raw, target, mode, pages, images, sensitive):
    fields, body = _split(raw)
    _validate(fields, body)
    matchers = _matchers(sensitive)
    warnings = _scan(fields, body, matchers)
    revision = fields["revision"]
    if mode == "create" and revision != 1:
        raise Refused("invalid_provenance")
    data = {**pages, target: raw, **images}
    try:
        files.manifest("", {}, data)
    except Refused as exc:
        codes = {issue["code"] for issue in exc.report["issues"]}
        if "image_signature" in codes:
            raise Refused("image_signature") from None
        if codes & {"dynamic_target", "invalid_link", "unsafe_link", "unapproved", "undefined_reference"}:
            raise Refused("unapproved_link") from None
        raise
    try:
        slugs = {path: wiki.derive_slug(path) for path in pages.keys() | {target}}
    except ValueError:
        raise Refused("invalid_slug") from None
    if len(set(slugs.values())) != len(slugs):
        raise Refused("slug_collision")
    if mode == "update":
        old, _ = _split(pages[target], existing=True)
        if revision <= old.get("revision", 0):
            raise Refused("invalid_provenance")
    features = _features(fields, body)
    candidates = []
    for path in sorted(pages.keys() - {target}):
        old, previous, raw_head = _split_with_head(pages[path], existing=True)
        if "title" not in old:
            old["title"] = next((line for level, line in HEADING.findall(previous) if level == "#"),
                                Path(path).stem)
        scan_fields = dict(old)
        if raw_head:
            scan_fields["frontmatter"] = _raw_frontmatter_text(raw_head)
        _scan(scan_fields, previous, matchers)
        other = _features(old, previous)
        scores = {key: len(value & other[key]) / len(value | other[key])
                  for key, value in features.items() if value & other[key]}
        if mode == "create" and "title" in scores:
            raise Refused("duplicate_title")
        if not scores:
            continue
        score = max(scores.get("title", 0), scores.get("terms", 0))
        if score >= 0.55:
            warnings.add("high_similarity")
        candidates.append(dict(path=path, slug=slugs[path], title=old["title"], reasons=list(scores),
                               score=round(score, 6)))
    candidates.sort(key=lambda item: (-item["score"], -len(item["reasons"]), item["path"]))
    return dict(revision=revision, warnings=sorted(warnings), dedup_candidates=candidates)
