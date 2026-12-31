"""Local catalog storage. Only explicit roots are enumerated. No tool is executed."""
from __future__ import annotations

import contextlib
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile

STATES = ("待核验", "可复用", "需适配", "仅参考", "停用")
MODES = ("skills", "tools", "project", "workspace", "flat")
TOOLDIRS = {"tools", "scripts", "bin", "工具", "脚本", "工具箱", "工具集", "utilities"}
EXT = {".exe", ".py", ".pyw", ".mjs", ".cjs", ".js", ".ts", ".sh", ".ps1",
       ".bat", ".cmd", ".lua", ".rb", ".jar", ".ahk", ".gd", ".jsx", ".com"}
SKIP = {"node_modules", "vendor", "__pycache__", "cache", "logs", "build", "out",
        "output", "dist", "test", "tests", "temp", "tmp", "venv", "envs", "data",
        "site-packages", "lib", "obj", "packages", "backups", "archive", "qa",
        "artifacts", "assets", "models", "runtime", "tools-cache", "third_party",
        "dependencies", "target", "备份", "存档", "留档", "素材", "样本", "缓存", "测试"}
DENY = re.compile(
    r"(?i)(?:^\.?env(?:[.-]|$)|\.env|credential|cookie|secret|token|password|passwd|"
    r"private[-_ ]?key|api[-_ ]?key|auth|login|profile|browser|session|keyring|keychain|"
    r"凭据|密钥|口令|密码|账号|账户|登录|令牌|^\.?(?:ssh|gnupg|aws|kube|pki|netrc|npmrc|git-credentials)$|"
    r"^id_(?:rsa|dsa|ed25519|ecdsa)|\.(?:pfx|key|pem|kdbx|crt|der|p12)$)")
SAFE_ID = re.compile(r"[a-z0-9][a-z0-9._-]{0,95}\Z")
FIELDS = ("name", "category", "kind", "tags", "aliases", "project", "purpose", "state",
          "note", "proof", "related", "path", "via", "members")
STATUS = {"missing": "入口缺失", "changed": "入口已变，需复核", "present": "入口在",
          "blocked": "路径受限", "session": "按会话核实"}


def canonical(path):
    raw = os.fspath(path)
    if not raw or raw.startswith(("\\\\", "//")) or any(ord(x) < 32 for x in raw):
        raise ValueError("需要本机路径")
    if ".." in Path(raw).parts:
        raise ValueError("请使用完整路径，不要用上级跳转")
    p = Path(os.path.abspath(os.path.expanduser(raw)))
    parts = [s.casefold().rstrip(" .") for s in p.parts[1:]]
    if (not parts or ".dsh" in parts and "profiles" in parts or
            any(DENY.search(s) or ":" in s for s in parts)):
        raise ValueError("已排除敏感路径或磁盘根目录")
    return p


def key(path):
    return os.path.normcase(str(canonical(path)))


def checked(path):
    """Reject links/junctions before descending, including parents of a missing leaf."""
    p = canonical(path)
    for node in [*reversed(p.parents), p]:
        try:
            info = node.lstat()
        except FileNotFoundError:
            return None
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024:
            raise ValueError("不跟随符号链接和目录联接")
    return info


def signature(path):
    info = checked(path)
    if info is None:
        return ""
    if stat.S_ISDIR(info.st_mode):
        return "directory"
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("不是本地普通文件")
    return f"{info.st_mtime_ns}:{info.st_size}"


def safe_name(name):
    low = name.lower()
    return not (low in SKIP or low.startswith((".", "_", "$", "~")) or DENY.search(name)
                or any(ord(c) < 32 for c in name))


def children(folder):
    try:
        if not checked(folder):
            return
        with os.scandir(folder) as it:
            for ent in sorted(it, key=lambda x: x.name.casefold()):
                if not safe_name(ent.name):
                    continue
                try:
                    if ent.is_symlink() or getattr(ent.stat(follow_symlinks=False),
                                                  "st_file_attributes", 0) & 1024:
                        continue
                    yield Path(ent.path), ent.is_dir(follow_symlinks=False)
                except OSError:
                    continue
    except FileNotFoundError:
        return


def skill_metadata(path, entry):
    """Only simple top-level name/description scalars, not a YAML evaluator."""
    fields = {}
    with path.open("rb") as f:
        lines = f.read(8192).decode("utf-8-sig", "replace").splitlines()
    if lines and lines[0].strip() == "---":
        for i, line in enumerate(lines[1:], 1):
            if line.rstrip() in ("---", "..."):
                break
            match = re.match(r"^(name|description):[ \t]*(.*)$", line)
            if not match:
                continue
            field, value = match.groups()
            if not value or re.fullmatch(r"[>|][+-]?\d?(?:\s+#.*)?", value.strip()):
                parts = []
                for more in lines[i+1:]:
                    if more and not more[0].isspace():
                        break
                    if more.strip():
                        parts.append(more.strip())
                value = " ".join(parts)
            value = value.strip(" \t'\"")[:320]
            if not DENY.search(value):
                fields[field] = value
    prev = entry.pop("declared", None)
    aliases = [a for a in entry.get("aliases", []) if a != prev]
    name = fields.get("name")
    if name and name != entry["name"]:
        entry["declared"] = name
        aliases.append(name)
    entry.update(aliases=list(dict.fromkeys(aliases)), purpose=fields.get("description", ""))


def discover(root, mode, project, excluded=()):
    """Bounded discovery. No recursive disk scan, no traversal through package trees."""
    def scripts(folder, label, full):
        for p, is_dir in children(folder):
            if is_dir:
                if not full and p.name.casefold() in TOOLDIRS:
                    yield from scripts(p, label, True)
                elif not full and p.name.casefold() == "skills":
                    yield from skills(p, label)
                elif full:
                    # A small tool bundled in its own subdirectory.
                    yield from skills(p, label, direct=True)
                    for file, sub in children(p):
                        if not sub and file.suffix.lower() in EXT:
                            yield file, label, "脚本"
                continue
            if p.suffix.lower() in EXT and (full or p.suffix.lower() not in {".js", ".ts", ".gd", ".lua"}):
                yield p, label, "程序" if p.suffix.lower() in {".exe", ".com"} else "脚本"
            elif full and not p.suffix and os.name != "nt" and os.access(p, os.X_OK):
                yield p, label, "程序"

    def skills(folder, label, direct=False):
        dirs = [folder] if direct else (p for p, sub in children(folder) if sub)
        for d in dirs:
            p = d / "SKILL.md"
            if d.name.casefold() != "tool-catalog" and p.is_relative_to(root) and checked(p):
                yield p, label, "Skill"

    if mode == "skills":
        yield from skills(root, project)
    elif mode == "flat":
        for p, is_dir in children(root):
            if not is_dir and p.suffix.lower() in EXT:
                yield p, project, "程序" if p.suffix.lower() == ".exe" else "脚本"
    elif mode == "tools":
        yield from scripts(root, project, True)
    elif mode == "project":
        yield from scripts(root, project, False)
        for host in (".agents", ".codex"):
            yield from skills(root / host / "skills", project)
    elif mode == "workspace":
        for d, sub in children(root):
            if sub and d.name.casefold() != "tool-catalog" and d.name not in excluded:
                yield from discover(d, "project", d.name)
    else:
        raise ValueError("未知来源类型")


def words(value):
    return list(dict.fromkeys(x.strip().lstrip("#") for x in
                              re.split(r"[,，、|;\n]+", value) if x.strip().lstrip("#")))


def make_auto(path, project, kind, source, stamp):
    name = path.parent.name if kind == "Skill" else path.stem
    labels = [part for part in re.split(r"[-_.\s]+", name) if len(part) >= 2]
    entry = dict(name=name, kind=kind, category=source.get("category") or kind,
                 tags=list(dict.fromkeys(source.get("tags", []) + labels)), aliases=[],
                 state="待核验", project=project, purpose="", path=str(path),
                 auto=True, stamp=stamp, added=str(date.today()))
    if kind == "Skill":
        skill_metadata(path, entry)
    return entry


def add_source(db, path, mode, project=None, category=None, tags=None):
    path = canonical(path)
    if mode not in MODES or not checked(path) or not path.is_dir():
        raise ValueError("来源必须是有效的本机目录")
    if path == Path.home() or path.name.lower() in {".dsh", ".codex", "users", "appdata", "windows"}:
        raise ValueError("请指定具体的项目或工具目录")
    existing = next((s for s in db["sources"] if key(s["path"]) == key(path)), None)
    if existing is None:
        existing = dict(path=str(path))
        db["sources"].append(existing)
    existing.update(mode=mode, project=project or path.name, category=category or "", tags=tags or [])


def validate(db):
    if db.get("version") != 1 or not isinstance(db["entries"], dict) or not isinstance(db["sources"], list):
        raise ValueError("目录版本或结构不符，未写入")
    seen = {}
    for uid, e in db["entries"].items():
        if not SAFE_ID.fullmatch(uid) or not e.get("name") or e.get("state") not in STATES:
            raise ValueError(f"条目字段无效 {uid}")
        if bool(e.get("via")) == bool(e.get("path")):
            raise ValueError(f"每项应有一个路径或会话入口 {uid}")
        for k in ("aliases", "related", "tags", "members"):
            if not isinstance(e.get(k, []), list) or not all(isinstance(i, str) for i in e.get(k, [])):
                raise ValueError(f"列表字段无效 {uid} {k}")
        for other in e.get("related", []):
            if other not in db["entries"] or other == uid:
                raise ValueError(f"关联条目无效 {uid} -> {other}")
        identity = key(e["path"]) if e.get("path") else ("via:" + e["via"].casefold())
        if identity in seen:
            raise ValueError(f"入口重复 {seen[identity]} / {uid}")
        seen[identity] = uid
        for member in e.get("members", []):
            canonical(member)
    for s in db["sources"]:
        canonical(s["path"])
        if s["mode"] not in MODES:
            raise ValueError("来源模式无效")


def refresh(db):
    entries = db["entries"]
    covered = {key(p) for e in entries.values() for p in e.get("members", [])}
    paths = {key(e["path"]): uid for uid, e in entries.items() if e.get("path")}
    new, issues = [], []
    for source in db["sources"]:
        root = canonical(source["path"])
        try:
            if not checked(root) or not root.is_dir():
                issues.append(f"来源不可用 {root}")
                continue
            ignored = set(source.get("exclude", []))
            for p, project, kind in discover(root, source["mode"], source["project"], ignored):
                if p.relative_to(root).parts[0] in ignored or p.relative_to(root).as_posix() in source.get("skip_files", []):
                    continue
                ident = key(p)
                if ident in paths or ident in covered:
                    continue
                try:
                    stamp = signature(p)
                    if not stamp or stamp == "directory":
                        continue
                    uid = "auto-" + hashlib.sha256(ident.encode()).hexdigest()[:16]
                    if uid in entries:
                        raise ValueError("已有自动编号，请检查入口")
                    entries[uid] = make_auto(p, project, kind, source, stamp)
                    new.append(uid)
                    paths[ident] = uid
                except (OSError, ValueError) as exc:
                    issues.append(f"{p.name} {type(exc).__name__}")
        except (ValueError, OSError) as exc:
            issues.append(f"来源无法读取 {root} {type(exc).__name__}")
    for e in entries.values():
        if not e.get("path"):
            e["availability"] = "session"
            continue
        try:
            stamp = signature(e["path"])
            if not stamp:
                e["availability"] = "missing"
            else:
                if e.get("auto") and e["kind"] == "Skill" and stamp != e.get("stamp"):
                    skill_metadata(Path(e["path"]), e)
                if e.get("auto") or "stamp" not in e:
                    e["stamp"] = stamp
                e["availability"] = "changed" if stamp != e["stamp"] else "present"
        except (OSError, ValueError):
            e["availability"] = "blocked"
    return new, issues


def register(db, uid, opts):
    entries = db["entries"]
    opts = {k: v for k, v in opts.items() if k in FIELDS and v is not None}
    if "path" in opts:
        opts["path"] = str(canonical(opts["path"]))
        if not signature(opts["path"]):
            raise ValueError("路径不存在，请先确认工具入口")
    if not uid or not SAFE_ID.fullmatch(uid):
        raise ValueError("编号请用小写字母、数字、点、横线或下划线")
    if "path" in opts and "via" in opts:
        raise ValueError("路径和会话入口只能选一个")
    inherited = {}
    for other, e in list(entries.items()):
        if other == uid:
            continue
        duplicate = (opts.get("path") and e.get("path") and key(opts["path"]) == key(e["path"])) or (
            opts.get("via") and opts["via"].casefold() == e.get("via", "").casefold())
        if duplicate:
            if not e.get("auto"):
                raise ValueError(f"入口已有登记，请更新 {other}")
            inherited = entries.pop(other)
            for item in entries.values():
                if other in item.get("related", []):
                    item["related"] = list(dict.fromkeys(uid if r == other else r for r in item["related"]))
    old = entries.get(uid, inherited)
    entry = dict(old)
    if not old:
        entry.update(category="通用", kind="工具", tags=[], aliases=[],
                     state="待核验", added=str(date.today()))
    if "path" in opts:
        entry.pop("via", None)
    if "via" in opts:
        entry.pop("path", None)
    if any(k in opts and opts[k] != old.get(k) for k in ("path", "via")):
        entry.pop("stamp", None)
        entry.pop("proof", None)
        entry["state"] = "待核验"
    entry.update(opts)
    if opts.get("proof"):
        entry.pop("stamp", None)
    if not entry.get("name") or not entry.get("tags") or not entry.get("purpose"):
        raise ValueError("请提供名称、标签和用途")
    entry["auto"] = False
    entries[uid] = entry
    validate(db)


def atomic(path, payload):
    if checked(path) and path.read_bytes() == payload:
        return False
    name = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".write-", delete=False) as handle:
            name = handle.name
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
        name = None
    finally:
        if name:
            Path(name).unlink(missing_ok=True)
    return True


@contextlib.contextmanager
def locked(folder):
    checked(folder)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / "catalog.lock"
    checked(path)
    with path.open("a+b") as file:
        if file.tell() == 0:
            file.write(b"0")
            file.flush()
        file.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(file.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(file, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == "nt":
                file.seek(0)
                msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(file, fcntl.LOCK_UN)


def load(folder, defaults=False):
    file = folder / "registry.json"
    if checked(file):
        db = json.loads(file.read_text(encoding="utf-8-sig"))
        validate(db)
        return db
    if (folder / "registry.previous.json").exists():
        raise ValueError("主表丢失，请先检查备份")
    db = dict(version=1, sources=[], entries={})
    if defaults:
        for d in (folder.parent / "skills", Path.home() / ".agents" / "skills"):
            if checked(d):
                add_source(db, d, "skills", "用户技能")
    return db


def save(folder, db, markdown):
    validate(db)
    payload = (json.dumps(db, indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
    file = folder / "registry.json"
    previous = file.read_bytes() if checked(file) else None
    if previous != payload:
        if previous is not None:
            atomic(folder / "registry.previous.json", previous)
        atomic(file, payload)
    atomic(folder / "catalog.md", markdown.encode("utf-8"))
