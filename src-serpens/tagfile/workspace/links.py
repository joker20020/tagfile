from pathlib import Path
import shutil
from uuid import UUID, uuid4

from .files import publish_verified, staged_copy
from .records import read_json, write_json


class Links:
    def __init__(self, store):
        self.store = store
        self.bindings = store.index_path.with_suffix(".links.json")

    def _bindings(self):
        return read_json(self.bindings) if self.bindings.exists() else {}

    def bind(self, entry_id, external):
        with self.store._lock:
            self._descriptor(self.store.entry_path(entry_id))
            target = external.resolve(strict=True)
            if target.is_relative_to(self.store.root):
                raise ValueError("请选择工作空间之外的文件或目录")
            links = self._bindings()
            links[entry_id] = str(target)
            write_json(self.bindings, links)
            return {"bound": True}

    @staticmethod
    def _descriptor(path):
        if path.suffix.casefold() != ".taglink" or path.is_symlink() or not path.is_file():
            raise ValueError("不是 Tagfile 链接")
        data = read_json(path)
        if data.get("version") != 1 or data.get("targetKind") not in {"directory", "file"}:
            raise ValueError("链接格式不受支持")
        return data

    def target(self, entry_id):
        descriptor = self._descriptor(self.store.entry_path(entry_id))
        local = self._bindings().get(entry_id)
        if not local:
            raise FileNotFoundError("此设备需要绑定链接目标")
        path = Path(local)
        if path.is_dir() != (descriptor["targetKind"] == "directory") or not path.exists():
            raise FileNotFoundError("链接目标不可访问")
        return path

    def add(self, external: Path, directory: str, operation: str):
        store = self.store
        with store._lock:
            target = external.resolve(strict=True)
            if target.is_relative_to(store.root) or store.root.is_relative_to(target):
                raise ValueError("链接目标不能与工作空间重叠")
            intent, state = store.files._intent(operation, {"link": target.name, "directory": directory})
            if "result" in state:
                return state["result"]
            path = store.files.destination(f"{directory}/{target.name}.taglink".lstrip("/"))
            if path.exists():
                raise FileExistsError(path)
            identity = str(uuid4())
            write_json(path, {"version": 1, "entryId": identity, "name": target.name,
                              "targetKind": "directory" if target.is_dir() else "file"})
            store.remember(identity, path.relative_to(store.root).as_posix())
            self.bind(identity, target)
            row = store._entry(path, {})
            row = store.record({**row, "id": identity}, state["request"], operation)
            write_json(intent, {**state, "status": "complete", "result": row})
            return row

    def materialize(self, entry_id, relative, operation, *, progress=lambda: None):
        store = self.store
        with store._lock:
            intent, state = store.files._intent(operation, {"materialize": entry_id, "path": relative})
            if "result" in state:
                return state["result"]
            destination = store.files.destination(relative)
            if "before" not in state:
                link = store.entry_path(entry_id)
                target = self.target(entry_id)
                state.update(before=store._entry(link, store._metadata(store._internal)))
                write_json(intent, state)
            else:
                link = store._resolve(state["before"]["path"])
                target = Path(self._bindings()[entry_id])
            if state["status"] == "prepared":
                staging = store.files._private_path("staging", operation)
                if staging.exists():
                    shutil.rmtree(staging) if staging.is_dir() else staging.unlink()
                def verified(identity):
                    state.update(status="verified", verifiedIdentity=identity)
                    write_json(intent, state)

                staged_copy(target, destination, staging, progress, verified)
                state["status"] = "copied"
                write_json(intent, state)
            elif state["status"] == "verified":
                staging = store.files._private_path("staging", operation)
                publish_verified(staging, destination, state["verifiedIdentity"])
                state["status"] = "copied"
                write_json(intent, state)
            before = state["before"]
            row = {**before, "path": relative, "name": destination.name, "kind": "entry",
                   "directory": destination.is_dir()}
            stat = destination.stat()
            row["filesystemId"] = f"{stat.st_dev}:{stat.st_ino}" if stat.st_ino else None
            row = store.record(row, state["request"], operation, before)
            store.remember(entry_id, relative)
            link.unlink(missing_ok=True)
            write_json(intent, {**state, "status": "complete", "result": row})
            return row
