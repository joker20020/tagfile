from pathlib import Path
import os
import shutil
from uuid import UUID, uuid4

from ..catalog.compat import Sidecar, transfer_sidecar
from .records import read_json, write_json


def list_attributes(info: os.stat_result, directory: bool) -> dict:
    """Timestamps in Unix milliseconds. Unix ctime is not a creation time."""
    created = getattr(info, "st_birthtime_ns", None)
    return {
        "size": None if directory else info.st_size,
        "modifiedAt": info.st_mtime_ns // 1_000_000,
        "createdAt": created // 1_000_000 if created is not None else None,
    }


def inventory(root: Path, *, skipped=None) -> list[Path]:
    if root.is_symlink() or root.is_junction():
        raise ValueError("目录操作不能通过符号链接或目录联接")
    if not root.is_dir():
        return [root]
    files = []

    def inaccessible(error):
        if skipped is None:
            raise error
        skipped.append(Path(error.filename).relative_to(root).as_posix())

    for parent, folders, names in os.walk(root, followlinks=False, onerror=inaccessible):
        directory = Path(parent)
        for name in folders[:] + names:
            path = directory / name
            relative = path.relative_to(root).as_posix()
            blocked = (path.is_symlink() or path.is_junction() or path.is_mount()
                       or name.casefold() in {".tagfile", ".ts"} or name.startswith(".tagfile-recovery-"))
            if blocked:
                if skipped is None:
                    if name.casefold() == ".ts" and not (path.is_symlink() or path.is_junction() or path.is_mount()):
                        files.append(path)
                        continue
                    raise ValueError(f"目录含内部数据、链接或挂载点：{relative}")
                if name in folders:
                    folders.remove(name)
                skipped.append(relative)
                continue
            if skipped is not None and name in names:
                try:
                    if not path.is_file():
                        raise ValueError("不是普通文件")
                    with path.open("rb"):
                        pass
                except (OSError, ValueError):
                    skipped.append(relative)
                    continue
            files.append(path)
    return files


def _copy_file(source: Path, target: Path, progress):
    import hashlib

    initial = source.stat()
    digest = hashlib.sha256()
    with source.open("rb") as reader, target.open("xb") as writer:
        while block := reader.read(1024 * 1024):
            progress()
            digest.update(block)
            writer.write(block)
        writer.flush()
        os.fsync(writer.fileno())
    with target.open("rb") as stream:
        ok = hashlib.file_digest(stream, "sha256").digest() == digest.digest()
    current = source.stat()
    if not ok or (current.st_size, current.st_mtime_ns) != (initial.st_size, initial.st_mtime_ns):
        raise IOError("源文件在复制期间变动，目标尚未提交")
    shutil.copystat(source, target)


def _identity(path):
    stat = path.stat()
    return [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns]


def publish_verified(staging, destination, identity):
    if staging.exists():
        if _identity(staging) != identity:
            raise ValueError("暂存内容已经改变")
        if destination.exists():
            raise FileExistsError(destination)
        staging.rename(destination)
    elif not destination.exists() or _identity(destination) != identity:
        raise ValueError("无法定位待提交内容")


def staged_copy(source: Path, target: Path, staging: Path, progress=lambda: None,
                verify=lambda _: None, *, skipped=None) -> None:
    if target.exists():
        raise FileExistsError(target)
    staging.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        listed = inventory(source, skipped=skipped)
        observed = {path: _identity(path) for path in listed}
        staging.mkdir()
        for item in listed:
            progress()
            destination = staging / item.relative_to(source)
            if item.is_dir():
                destination.mkdir(parents=True, exist_ok=True)
            else:
                destination.parent.mkdir(parents=True, exist_ok=True)
                _copy_file(item, destination, progress)
        check_skipped = [] if skipped is not None else None
        if (set(inventory(source, skipped=check_skipped)) != set(listed)
                or any(_identity(path) != identity for path, identity in observed.items())):
            raise IOError("源目录在复制期间变动")
        if skipped is not None:
            skipped[:] = sorted(set(skipped) | set(check_skipped))
    else:
        _copy_file(source, staging, progress)
    progress()
    identity = _identity(staging)
    verify(identity)
    publish_verified(staging, target, identity)


class FileManager:
    def __init__(self, store):
        self.store = store

    def _intent(self, operation, request):
        path = self.store._internal / "intents" / f"{UUID(operation)}.json"
        if path.exists():
            data = read_json(path)
            if data["request"] != request:
                raise ValueError("操作 ID 已用于其他请求")
            return path, data
        return path, {"request": request, "status": "prepared"}

    def destination(self, relative):
        if not relative or len(relative) > 32000:
            raise ValueError("请提供工作空间内的目标名称")
        path = self.store._resolve(relative)
        if path == self.store.root:
            raise ValueError("不能以工作空间根目录为操作目标")
        if not path.parent.is_dir():
            raise FileNotFoundError(path.parent)
        for part in Path(relative).parts:
            if part.endswith((".", " ")) or any(c in '<>:"|?*' or ord(c) < 32 for c in part):
                raise ValueError("Windows 不支持该文件名")
            if part.split(".")[0].upper() in {
                "CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10)),
            }:
                raise ValueError("Windows 保留文件名")
        return path

    def mkdir(self, relative, operation):
        with self.store._lock:
            intent, state = self._intent(operation, {"mkdir": relative})
            if "result" in state:
                return state["result"]
            target = self.destination(relative)
            target.mkdir()
            row = self.store.observe(target)
            write_json(intent, {**state, "status": "complete", "result": row})
            return row

    def _move(self, action, entry_id, relative, operation, *, progress=lambda: None, guard=None):
        store = self.store
        with store._lock:
            internal = store._internal
            intent, state = self._intent(operation, {"action": action, "entry": entry_id, "target": relative})
            if "result" in state:
                return state["result"]
            if "before" not in state:
                trash = self._private_path("trash", entry_id)
                if action == "restore":
                    before = store._metadata(internal)[entry_id]
                    if not before.get("deleted"):
                        raise ValueError("条目不在回收区")
                    source = trash
                else:
                    source = store.entry_path(entry_id)
                    before = store._entry(source, store._metadata(internal))
                target = trash if action == "recycle" else self.destination(relative or before["path"])
                if target == source or target.is_relative_to(source):
                    raise ValueError("目录不能移入自身")
                if target.exists():
                    raise FileExistsError(target)
                inventory(source)
                state |= {"source": source.relative_to(store.root).as_posix(), "target": target.relative_to(store.root).as_posix(),
                          "sourceIdentity": _identity(source), "before": before,
                          "resultId": str(uuid4()) if action == "copy" else entry_id}
                write_json(intent, state)
            else:
                before = state["before"]
                source, target = self._resume_paths(state)
            if source.exists() and state.get("sourceIdentity") and _identity(source)[:2] != state["sourceIdentity"][:2]:
                raise ValueError("操作源已被替换")
            if not before["directory"]:
                transfer_sidecar(source, target, copying=(action == "copy"), check_only=True)
            target.parent.mkdir(parents=True, exist_ok=True)
            if action == "copy":
                staging = self._private_path("staging", operation)
                if state["status"] == "prepared":
                    if staging.exists():
                        shutil.rmtree(staging) if staging.is_dir() else staging.unlink()
                    def verified(identity):
                        state.update(status="verified", verifiedIdentity=identity)
                        write_json(intent, state)

                    staged_copy(source, target, staging, progress, verified)
                elif state["status"] == "verified":
                    publish_verified(staging, target, state["verifiedIdentity"])
            elif source.exists():
                if target.exists():
                    raise FileExistsError(target)
                if guard:
                    guard(source, before)
                source.rename(target)
            elif not target.exists() or _identity(target)[:2] != state.get("sourceIdentity", [])[:2]:
                raise FileNotFoundError(source)
            state["status"] = "moved"
            write_json(intent, state)
            if not before["directory"]:
                transfer_sidecar(source, target, copying=(action == "copy"))
            if action == "recycle":
                row = {**before, "deleted": True}
            else:
                row = {**before, "id": state["resultId"], "path": target.relative_to(store.root).as_posix(),
                       "name": target.name, "deleted": False}
                stat = target.stat()
                row["filesystemId"] = f"{stat.st_dev}:{stat.st_ino}" if stat.st_ino else None
                if action == "copy":
                    row["revision"] = 0
                store.remember(row["id"], row["path"])
            row = store.record(row, state["request"], operation, before if action != "copy" else None)
            if action in {"move", "copy"} and target.is_dir():
                store.relocate_children(before["path"], row["path"], copying=action == "copy")
            write_json(intent, {**state, "status": "complete", "result": row})
            return row

    def move(self, entry_id, relative, operation):
        return self._move("move", entry_id, relative, operation)

    def copy(self, entry_id, relative, operation):
        return self._move("copy", entry_id, relative, operation)

    def recycle(self, entry_id, operation, *, guard=None):
        return self._move("recycle", entry_id, "", operation, guard=guard)

    def restore(self, entry_id, operation):
        return self._move("restore", entry_id, "", operation)

    def purge(self, entry_id, operation, *, expected=None):
        store = self.store
        with store._lock:
            request = {"action": "purge", "entry": entry_id}
            intent, state = self._intent(operation, request)
            if "result" in state:
                return state["result"]
            target = self._private_path("trash", entry_id)
            staging = self._private_path("purge", operation)
            if state["status"] == "prepared":
                row = store._metadata(store._internal).get(entry_id)
                if not row or not row.get("deleted") or not target.exists():
                    raise ValueError("条目不在本机回收区")
                if expected is not None:
                    if target.is_symlink() or not target.is_file() or target.stat().st_nlink != 1 or _identity(target) != expected:
                        raise ValueError("清理对象已改变")
                    state["expected"] = expected
                inventory(target)
                state.update(status="purging", directory=row["directory"], identity=_identity(target)[:2])
                write_json(intent, state)
            if not state["directory"]:
                sidecar = Sidecar(target).path
                if any(path.is_symlink() or path.is_junction() or path.is_mount()
                       for path in (sidecar.parent, sidecar)):
                    raise ValueError("回收区伴随文件已被重定向")
            if state["status"] == "purging":
                if target.exists():
                    if (staging.exists() or _identity(target)[:2] != state["identity"]
                            or "expected" in state and _identity(target) != state["expected"]):
                        raise ValueError("回收区条目已改变")
                    staging.parent.mkdir(parents=True, exist_ok=True)
                    target.rename(staging)
                state["status"] = "retired"
                write_json(intent, state)
            if staging.exists():
                if (_identity(staging)[:2] != state["identity"]
                        or "expected" in state and _identity(staging) != state["expected"]):
                    raise ValueError("待删除内容已改变")
                inventory(staging)
                if staging.is_dir():
                    shutil.rmtree(staging)
                else:
                    staging.unlink()
            if not state["directory"]:
                sidecar.unlink(missing_ok=True)
            result = {"purged": True}
            write_json(intent, {**state, "status": "complete", "result": result})
            return result

    def trash(self):
        with self.store._lock:
            parent = self.store._internal / "trash"
            if parent.is_symlink() or parent.is_junction() or parent.is_mount():
                raise ValueError("回收区已被重定向")
            return [row for row in self.store._metadata(self.store._internal).values()
                    if row.get("deleted") and (parent / str(UUID(row["id"]))).exists()]

    def _private_path(self, directory, identity):
        parent = self.store._internal / directory
        path = parent / str(UUID(identity))
        if any(item.is_symlink() or item.is_junction() or item.is_mount() for item in (parent, path)):
            raise ValueError("操作区目录或文件已被重定向")
        return path

    def _resume_paths(self, state):
        request = state["request"]
        action, entry_id = request["action"], request["entry"]
        if action == "restore":
            source = self._private_path("trash", entry_id)
        else:
            source = self.store._resolve(state["source"].replace("\\", "/"))
        if action == "recycle":
            target = self._private_path("trash", entry_id)
        else:
            target = self.destination(state["target"].replace("\\", "/"))
        return source, target

    def recover(self):
        internal = self.store._internal
        for intent in (internal / "intents").glob("*.json"):
            data = read_json(intent)
            request = data["request"]
            try:
                if request.get("action") == "purge" and data["status"] in {"purging", "retired"}:
                    self.purge(request["entry"], intent.stem)
                    continue
                if data["status"] == "prepared" and request.get("action") in {"move", "recycle", "restore"}:
                    source, target = self._resume_paths(data)
                    if source.exists() or not target.exists() or _identity(target)[:2] != data.get("sourceIdentity", [])[:2]:
                        continue
                elif data["status"] not in {"verified", "moved", "copied"}:
                    continue
                if "materialize" in request:
                    self.store.links.materialize(request["materialize"], request["path"], intent.stem)
                elif request.get("action") in {"move", "copy", "recycle", "restore"}:
                    self._move(request["action"], request["entry"], request["target"], intent.stem)
            except (OSError, ValueError, KeyError):
                continue
