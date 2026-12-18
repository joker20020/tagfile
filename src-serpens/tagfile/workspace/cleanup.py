"""File-only cleanup. A scan produces an in-process snapshot, never a list of client-supplied paths."""

from fnmatch import fnmatchcase
import os
from pathlib import Path
from stat import S_ISDIR, S_ISREG
from time import time_ns
from uuid import uuid4

from ..catalog.compat import Sidecar
from . import cleanup_rules
from .index_rules import SYSTEM_DIRS
from .mount import is_utf8_path


BATCH_LIMIT = 200
DAY = 86_400_000_000_000
BLOCKED = {name.casefold() for name in SYSTEM_DIRS} | {
    ".tagfile", ".ts", ".git", ".svn", ".hg", ".ssh", ".gnupg", ".aws", "program files", "program files (x86)",
    "programdata", "boot", "efi", "msocache", "$windows.~bt", "windows.old",
}
INTERVALS = (1, 24, 168)


def _protected(store, path):
    if path.is_relative_to(store.device_path.parent.parent):
        return True
    if os.name == "posix" and len(path.parts) > 1 and path.parts[1] in {
        "boot", "dev", "etc", "proc", "sys", "bin", "sbin", "lib", "lib64", "usr", "run", "System", "Library",
    }:
        return True
    if os.name == "nt":
        for key in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData"):
            if os.environ.get(key) and path.is_relative_to(Path(os.environ[key])):
                return True
    return any(part.casefold() in BLOCKED for part in path.parts)


def _safe_dir(store, path):
    info = path.lstat()
    return (S_ISDIR(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400
            and not path.is_symlink() and not path.is_junction() and not _protected(store, path)
            and (path == store.root or not path.is_mount() and not (path / ".tagfile").exists()))


def _parts(store, directory):
    if (not isinstance(directory, str) or not is_utf8_path(directory) or len(directory) > 32000
            or "\\" in directory or ":" in directory or any(ord(c) < 32 for c in directory)):
        raise ValueError("清理目录无效")
    if not directory and store.root == store.root.parent:
        raise ValueError("磁盘根目录工作空间必须指定清理子目录")
    parts = directory.split("/") if directory else ()
    for part in parts:
        if part in {"", "..", "."} or part.endswith((" ", ".")) or part.casefold() in BLOCKED:
            raise ValueError("清理目录无效")
    return parts


def _scope(store, directory):
    parts = _parts(store, directory)
    path = store.root
    if not _safe_dir(store, path):
        raise ValueError("此工作空间受保护")
    for part in parts:
        path /= part
        if not _safe_dir(store, path):
            raise ValueError("清理目录受保护或已被重定向")
    return path


def locations(store):
    result = {"drive": store.root.parent == store.root}
    local = os.environ.get("LOCALAPPDATA")
    paths = {"downloads": Path.home() / "Downloads"}
    if local and os.name == "nt":
        paths["temp"] = Path(local) / "Temp"
    for key, path in paths.items():
        try:
            relative = path.relative_to(store.root).as_posix()
            relative = "" if relative == "." else relative
            _scope(store, relative)
            result[key] = relative
        except (ValueError, OSError):
            pass
    return result


def validate(store, plan, *, saving=True):
    if (not isinstance(plan, dict) or plan.get("mode") not in ("off", "scan", "clean")
            or type(plan.get("hours")) is not int or plan["hours"] not in INTERVALS
            or not isinstance(plan.get("rules"), list) or len(plan["rules"]) > 32):
        raise ValueError("清理计划无效")
    rules = []
    ids = set()
    for rule in plan["rules"]:
        if isinstance(rule, dict) and ("targets" in rule or "id" in rule):
            checked = cleanup_rules.validate_stored(rule)
            if checked["id"] in ids:
                raise ValueError("重复的规则 ID")
            ids.add(checked["id"])
            if saving:
                expand(store, checked)
            rules.append(checked)
            continue
        if (not isinstance(rule, dict) or not isinstance(rule.get("name"), str)
                or not 1 <= len(rule["name"].strip()) <= 80 or not is_utf8_path(rule["name"])
                or not isinstance(rule.get("patterns"), list) or not 1 <= len(rule["patterns"]) <= 32
                or any(type(rule.get(key)) is not bool for key in ("enabled", "recursive", "permanent"))
                or type(rule.get("days")) is not int or not 1 <= rule["days"] <= 36500
                or type(rule.get("minMiB")) is not int or not 0 <= rule["minMiB"] <= 10_000_000):
            raise ValueError("清理规则无效")
        for item in rule["patterns"]:
            if (not isinstance(item, str) or not item.strip() or len(item) > 255 or not is_utf8_path(item)
                    or any(c in item for c in "/\\:") or any(ord(c) < 32 for c in item)):
                raise ValueError("仅支持文件名通配符")
        _parts(store, rule.get("directory"))
        if saving and rule["enabled"]:
            try:
                _scope(store, rule["directory"])
            except FileNotFoundError:
                # A removed folder must not prevent pausing an existing schedule.
                if plan["mode"] != "off":
                    raise
        rules.append({k: rule[k] for k in ("name", "directory", "patterns", "enabled", "recursive",
                                           "permanent", "days", "minMiB")})
    if plan["mode"] != "off" and not any(rule["enabled"] for rule in rules):
        raise ValueError("自动任务需要至少一条启用的规则")
    return {"mode": plan["mode"], "hours": plan["hours"], "rules": rules}


def _glob(parts, pattern):
    if "/" not in pattern:
        return fnmatchcase(parts[-1], pattern.casefold())
    positions = {0}
    for token in pattern.casefold().split("/"):
        if token == "**":
            positions = range(min(positions), len(parts) + 1)
        else:
            positions = {i + 1 for i in positions if i < len(parts) and fnmatchcase(parts[i], token)}
        if not positions:
            return False
    return len(parts) in positions


def _relative(store, path):
    name = path.relative_to(store.root).as_posix()
    return "" if name == "." else name


def _specs(store, rule):
    if not cleanup_rules.applies(rule):
        return
    for target in rule["targets"]:
        if not cleanup_rules.applies(target):
            continue
        for pattern in target["paths"]:
            spec = cleanup_rules.components(store.root, pattern)
            if spec is None:
                continue
            literal, segments = spec
            parts = [*literal, *segments]
            if not literal and segments and store.root.parent == store.root and any(c in segments[0] for c in "*?["):
                # Skip project discovery at drive level, keeping the other preset paths usable.
                if rule["id"] in cleanup_rules.builtins():
                    continue
                raise ValueError("请在盘符下指定清理范围")
            _parts(store, "/".join(parts))
            if any(part.casefold() in {"system32", "winsxs", "installer"} for part in parts):
                raise ValueError("系统目录受保护")
            yield target, literal, segments


def expand(store, rule, *, maximum=128):
    """Expand globs one directory at a time, never walking outside the registered root."""
    if "targets" not in rule:
        return [rule]
    result = []
    seen = set()
    home = Path.home()
    personal = {home, home.parent, home / "Desktop", home / "Documents", home / "Downloads"}
    for target, literal, segments in _specs(store, rule):
        try:
            # A drive root is allowed as an intermediate, never as a cleanup target.
            base = _scope(store, "/".join(literal)) if literal else store.root
        except (ValueError, OSError):
            continue
        paths = [base]
        for segment in segments:
            children = []
            for parent in paths:
                try:
                    if not _safe_dir(store, parent):
                        continue
                    if not any(c in segment for c in "*?["):
                        child = parent / segment
                        if _safe_dir(store, child):
                            children.append(child)
                    else:
                        with os.scandir(parent) as files:
                            for item in files:
                                if (is_utf8_path(item.name) and fnmatchcase(item.name.casefold(), segment.casefold())
                                        and item.is_dir(follow_symlinks=False) and _safe_dir(store, Path(item.path))):
                                    children.append(Path(item.path))
                                    if len(children) > maximum:
                                        raise ValueError("目标目录过多，请缩小匹配范围")
                except OSError:
                    continue
            paths = children
        for path in paths:
            relative = _relative(store, path)
            try:
                _scope(store, relative)
            except (OSError, ValueError):
                continue
            if not rule["report"] and path in personal and (
                    not target["include"] or any(item in {"*", "**", "**/*"} for item in target["include"])):
                raise ValueError("请指定更具体的个人目录或文件匹配条件")
            key = (path, tuple(target["include"]), tuple(target["exclude"]))
            if key in seen:
                continue
            seen.add(key)
            result.append({**rule, "directory": relative, "patterns": ["*"], "include": target["include"],
                           "exclude": target["exclude"]})
            if len(result) > maximum:
                raise ValueError("目标目录过多，请缩小匹配范围")
    return result


def _sensitive(path):
    name = path.name.casefold()
    parts = {part.casefold() for part in path.parts}
    return (name.startswith(("cookies", "login data", "history", "web data", "places.sqlite", "key4.db",
                             "logins.json", "bookmarks", "sessionstore", "favicons"))
            or name in {"local state", "preferences", "secure preferences", "wallet.dat"}
            or path.suffix.casefold() in {".gguf", ".safetensors", ".vhd", ".vhdx", ".qcow2", ".vmdk", ".vdi"}
            or bool(parts & {".ollama", ".lmstudio", "huggingface", "wechat files", "filerecv",
                             "local storage", "session storage", "indexeddb", "sessions", "passwords"}))


def _allowed(path, rule, root, *, folder=False):
    parts = tuple(p.casefold() for p in path.relative_to(root).parts)
    if any(_glob(parts, item) for item in rule.get("exclude", ())):
        return False
    return folder or not rule.get("include") or any(_glob(parts, item) for item in rule["include"])


def _candidate(store, path, rule, now):
    if _sensitive(path):
        return None
    if (not is_utf8_path(path.name) or path.suffix.casefold() == ".taglink"
            or path.name.casefold() in BLOCKED or path.name.startswith(".tagfile-")
            or not any(fnmatchcase(path.name.casefold(), pattern.casefold()) for pattern in rule["patterns"])):
        return None
    info = path.lstat()
    # Do not follow NTFS reparse points, recall cloud placeholders or unlink shared files.
    if (not S_ISREG(info.st_mode) or info.st_nlink != 1 or not info.st_ino
            or getattr(info, "st_file_attributes", 0) & (0x400 | 0x1000 | 0x4 | 0x1)
            or info.st_size < rule["minMiB"] * 1024 * 1024
            or info.st_mtime_ns > now - rule["days"] * DAY):
        return None
    sidecar = Sidecar(path, directory=False).path
    if sidecar.parent.is_symlink() or sidecar.parent.is_junction() or sidecar.is_symlink() or sidecar.exists():
        return None
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]


def _managed(row):
    return row["tags"] or row["fields"] or row["description"] or row["kind"] != "entry"


def scan(store, plan, progress, *, reports=None):
    now = time_ns()
    snapshot = store.listing_snapshot(refresh=True)
    matches = {}
    visited = skipped = 0
    reported = set()
    # Never offer a report-only file for deletion, even under a second, broader rule.
    original = sorted(plan["rules"], key=lambda rule: (not rule.get("report", False), rule["permanent"]))
    scopes = [scope for rule in original if rule["enabled"] for scope in expand(store, rule)]
    report_rows = {}
    for rule in scopes:
        try:
            base = _scope(store, rule["directory"])
            pending = [base]
        except (ValueError, OSError):
            skipped += 1
            continue
        report = None
        if rule.get("report"):
            key = (rule["id"], rule["directory"])
            if key not in report_rows:
                report_rows[key] = {"id": rule["id"], "name": rule["name"], "directory": rule["directory"],
                                    "count": 0, "bytes": 0, "risk": rule["risk"]}
                if reports is not None:
                    reports.append(report_rows[key])
            report = report_rows[key]
        while pending:
            store._internal
            folder = pending.pop()
            try:
                if not _safe_dir(store, folder):
                    continue
                with os.scandir(folder) as files:
                    for file in files:
                        visited += 1
                        if visited % 512 == 0:
                            progress(visited, 0)
                            store._internal
                        if not is_utf8_path(file.name):
                            continue
                        path = folder / file.name
                        try:
                            if file.is_dir(follow_symlinks=False):
                                if rule["recursive"] and _allowed(path, rule, base, folder=True) and _safe_dir(store, path):
                                    pending.append(path)
                                continue
                            if path in reported or not _allowed(path, rule, base):
                                continue
                            if report is not None:
                                info = path.lstat()
                                if (S_ISREG(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400
                                        and info.st_size >= rule["minMiB"] * 1024 * 1024
                                        and info.st_mtime_ns <= now - rule["days"] * DAY):
                                    reported.add(path)
                                    report["count"] += 1
                                    report["bytes"] += info.st_size
                                continue
                            identity = _candidate(store, path, rule, now)
                            if not identity:
                                continue
                            relative = path.relative_to(store.root).as_posix()
                            if relative in matches:
                                continue
                            row = store._entry(path, snapshot.metadata, snapshot=snapshot)
                            if _managed(row):
                                skipped += 1
                                continue
                            matches[relative] = {"path": relative, "identity": identity, "rule": rule, "id": row["id"]}
                            if len(matches) >= BATCH_LIMIT:
                                return list(matches.values()), skipped
                        except (OSError, ValueError):
                            skipped += 1
            except OSError:
                skipped += 1
    return list(matches.values()), skipped


def apply(store, items, progress):
    result = {"recycled": 0, "deleted": 0, "deletedBytes": 0, "skipped": 0, "errors": []}
    for index, item in enumerate(items):
        progress(index, len(items))
        store._internal
        rule = item["rule"]
        if rule.get("report") or rule.get("risk", "L1") != "L1":
            result["skipped"] += 1
            continue
        relative = item["path"]
        expected = item["identity"]

        def verify(path, row):
            if (path.relative_to(store.root).as_posix() != relative or row["id"] != item["id"] or _managed(row)
                    or row["directory"] or row["path"] != relative):
                raise ValueError("条目已改变")
            parent = path.parent.relative_to(store.root).as_posix()
            _scope(store, "" if parent == "." else parent)
            if _candidate(store, path, rule, time_ns()) != expected:
                raise ValueError("文件已改变")

        try:
            with store._lock:
                path = store._resolve(relative)
                if _candidate(store, path, rule, time_ns()) != expected:
                    raise ValueError("扫描后文件已改变")
                row = store._entry(path, store._metadata(store._internal))
                verify(path, row)
                store.remember(row["id"], relative)
                store.files.recycle(row["id"], str(uuid4()), guard=verify)
                result["recycled"] += 1
                if rule["permanent"]:
                    # Stage with the normal recoverable operation first. Only purge the very
                    # same file, never other trash or a replacement at the old path.
                    store.files.purge(row["id"], str(uuid4()), expected=expected)
                    result["recycled"] -= 1
                    result["deleted"] += 1
                    result["deletedBytes"] += expected[2]
        except (OSError, ValueError, KeyError):
            result["skipped"] += 1
            if len(result["errors"]) < 5:
                result["errors"].append(relative)
    progress(len(items), len(items))
    return result
