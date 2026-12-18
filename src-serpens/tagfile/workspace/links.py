from pathlib import Path, PurePosixPath
import shutil
from stat import S_ISDIR, S_ISREG
from uuid import UUID, uuid4

from ..platform.files import open_default, preview_text
from .files import _identity, list_attributes, publish_verified, staged_copy
from .migration import describe, fingerprint
from .records import read_json, write_json


class Links:
    def __init__(self, store):
        self.store = store
        self.bindings = store.device_path.with_suffix(".links.json")
        self.originals = store.device_path.with_suffix(".originals.json")

    def _tree_path(self, entry_id):
        return self.store.device_path.with_suffix(".link-trees") / f"{UUID(entry_id)}.json"

    def _bindings(self):
        return read_json(self.bindings) if self.bindings.exists() else {}

    def _validate_target(self, path, kind):
        path = path.resolve(strict=True)
        state = path.stat()
        private_root = self.store.device_path.parent.parent
        if (path.is_relative_to(self.store.root) or self.store.root.is_relative_to(path)
                or path.is_relative_to(private_root) or private_root.is_relative_to(path)):
            raise ValueError("请选择与工作空间及 Tagfile 私有数据无重叠的外部目标")
        if not (S_ISDIR(state.st_mode) if kind == "directory" else S_ISREG(state.st_mode)):
            raise ValueError("目标的类型与链接不同")
        return path, [state.st_dev, state.st_ino]

    def bind(self, entry_id, external):
        with self.store._lock:
            descriptor = self._descriptor(self.store.entry_path(entry_id))
            target, identity = self._validate_target(external, descriptor["targetKind"])
            if descriptor["targetKind"] == "directory":
                self._save_tree(entry_id, target)
            links = self._bindings()
            links[entry_id] = {"path": str(target), "identity": identity}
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
        return self._bound_target(entry_id, descriptor["targetKind"])

    def _bound_target(self, entry_id, kind):
        local = self._bindings().get(entry_id)
        if not local:
            raise FileNotFoundError("此设备需要绑定链接目标")
        binding = local if isinstance(local, dict) else {"path": local}
        stored = Path(binding["path"])
        path, identity = self._validate_target(stored, kind)
        if path != stored or binding.get("identity", identity) != identity:
            raise ValueError("链接目标已改变，请重新绑定")
        if "identity" not in binding:
            with self.store._lock:
                links = self._bindings()
                if links.get(entry_id) != local:
                    raise ValueError("链接绑定已改变，请重试")
                links[entry_id] = {"path": str(path), "identity": identity}
                write_json(self.bindings, links)
        return path

    @staticmethod
    def _parts(relative: str):
        if "\\" in relative or ":" in relative or relative.startswith("/") or "\x00" in relative:
            raise ValueError("需要提供链接内的相对路径")
        parts = PurePosixPath(relative).parts
        for part in parts:
            if part.casefold() in {"..", ".tagfile", ".ts"} or part.startswith(".tagfile-recovery-"):
                raise ValueError("不能访问链接之外的路径或内部目录")
        return parts

    def _child(self, root: Path, relative: str) -> Path:
        device = root.stat().st_dev
        path = root
        for part in self._parts(relative):
            path /= part
            if path.is_symlink() or path.is_junction() or path.is_mount() or path.stat().st_dev != device:
                raise ValueError("该条目指向链接之外的路径")
        if path.resolve(strict=True) != path:
            raise ValueError("目录边界已改变")
        return path

    def _directory_listing(self, root, directory):
        items, skipped = [], []
        for child in directory.iterdir():
            if child.name.casefold() in {".tagfile", ".ts"} or child.name.startswith(".tagfile-recovery-"):
                continue
            try:
                path = self._child(root, child.relative_to(root).as_posix())
                info = path.stat()
                if not (S_ISDIR(info.st_mode) or S_ISREG(info.st_mode)):
                    raise ValueError("不是普通文件或目录")
            except (OSError, ValueError):
                skipped.append(child.name)
                continue
            is_directory = S_ISDIR(info.st_mode)
            items.append({"name": path.name, "path": path.relative_to(root).as_posix(),
                          "directory": is_directory, **list_attributes(info, is_directory)})
        items.sort(key=lambda item: (not item["directory"], item["name"].casefold(), item["name"]))
        return {"name": directory.name, "entries": items, "skipped": sorted(skipped)[:256]}

    def _save_tree(self, entry_id, root):
        saved = {}
        pending = [""]
        while pending:
            relative = pending.pop()
            try:
                directory = self._child(root, relative)
                listing = self._directory_listing(root, directory)
            except (OSError, ValueError):
                if not relative:
                    raise
                listing = {"name": PurePosixPath(relative).name, "entries": [], "skipped": [relative]}
            saved[relative] = listing
            pending.extend(item["path"] for item in listing["entries"] if item["directory"])
        write_json(self._tree_path(entry_id), saved)

    def browse(self, entry_id, relative, *, offset, limit):
        if offset < 0 or not 1 <= limit <= 256:
            raise ValueError("无效的页范围")
        relative = "/".join(self._parts(relative))
        with self.store._lock:
            descriptor = self._descriptor(self.store.entry_path(entry_id))
            if descriptor["targetKind"] != "directory":
                raise NotADirectoryError("该链接指向文件")
            tree = self._tree_path(entry_id)
            try:
                root = self._bound_target(entry_id, "directory")
            except (OSError, ValueError):
                if not tree.is_file():
                    raise
                listing = read_json(tree).get(relative)
                if listing is None:
                    raise FileNotFoundError("保存的结构中没有此目录") from None
                offline = True
            else:
                listing = self._directory_listing(root, self._child(root, relative))
                if not tree.is_file():
                    self._save_tree(entry_id, root)
                offline = False
        items = listing["entries"]
        end = offset + limit
        return {**listing, "entries": items[offset:end], "total": len(items),
                "nextOffset": end if end < len(items) else None, "offline": offline}

    def preview(self, entry_id, relative):
        with self.store._lock:
            return preview_text(self.preview_path(entry_id, relative))

    def preview_path(self, entry_id, relative):
        return self._child(self.target(entry_id), relative)

    def open_child(self, entry_id, relative):
        with self.store._lock:
            open_default(self._child(self.target(entry_id), relative))

    def add_child(self, entry_id, relative, directory, operation):
        if not relative:
            raise ValueError("请选择外部目录中的子条目")
        with self.store._lock:
            target = self._child(self.target(entry_id), relative)
            return self.add(target, directory, operation)

    def add(self, external: Path, directory: str, operation: str):
        store = self.store
        with store._lock:
            kind = "directory" if external.is_dir() else "file"
            target, identity = self._validate_target(external, kind)
            intent, state = store.files._intent(operation, {"link": target.name, "directory": directory})
            if "result" in state:
                return state["result"]
            path = store.files.destination(f"{directory}/{target.name}.taglink".lstrip("/"))
            if path.exists():
                raise FileExistsError(path)
            link_id = str(uuid4())
            if kind == "directory":
                self._save_tree(link_id, target)
            write_json(path, {"version": 1, "entryId": link_id, "name": target.name, "targetKind": kind})
            store.remember(link_id, path.relative_to(store.root).as_posix())
            links = self._bindings()
            links[link_id] = {"path": str(target), "identity": identity}
            write_json(self.bindings, links)
            row = store._entry(path, {})
            row = store.record({**row, "id": link_id}, state["request"], operation)
            write_json(intent, {**state, "status": "complete", "result": row})
            return row

    def plan_migration(self, entry_id, relative):
        with self.store._lock:
            target = self.target(entry_id)
            destination = self.store.files.destination(relative)
            return {**describe(target), "destination": relative,
                    "collision": destination.exists(), "name": target.name}

    def _originals(self):
        return read_json(self.originals) if self.originals.exists() else {}

    def original(self, entry_id):
        with self.store._lock:
            row = self._originals().get(entry_id)
            if not row:
                return None
            return {"name": Path(row["path"]).name, "state": row["state"], "canRecover": bool(row.get("saved")),
                    "skipped": row["skipped"]}

    def move_original(self, entry_id):
        store = self.store
        with store._lock:
            originals = self._originals()
            row = originals[entry_id]
            original = Path(row["path"])
            if row["skipped"]:
                raise ValueError("迁入时跳过了部分内容，外部原件需要保留")
            quarantine = original.with_name(".tagfile-recovery-" + str(UUID(entry_id)))
            if quarantine.is_symlink() or quarantine.is_junction():
                raise ValueError("保存原件的位置已被重定向")
            if row["state"] in {"moving", "retained"} and not original.exists() and quarantine.exists():
                if quarantine.resolve(strict=True) != quarantine or _identity(quarantine)[:2] != row["identity"]:
                    raise ValueError("无法验证原件的恢复副本")
            else:
                source, identity = self._validate_target(original, row["kind"])
                if source != original or identity != row["identity"] or quarantine.exists():
                    raise ValueError("原件已改变或恢复位置已被占用")
                destination = store.entry_path(entry_id)
                if fingerprint(source) != row["fingerprint"] or fingerprint(destination) != row["fingerprint"]:
                    raise ValueError("原件或空间副本与迁入版本不同")
                row["state"] = "moving"
                write_json(self.originals, originals)
                if original.resolve(strict=True) != original or _identity(original)[:2] != row["identity"]:
                    raise ValueError("原件位置已改变")
                original.rename(quarantine)
            row.update(state="retained", saved=str(quarantine))
            write_json(self.originals, originals)
            return self.original(entry_id)

    def restore_original(self, entry_id):
        with self.store._lock:
            originals = self._originals()
            row = originals[entry_id]
            original = Path(row["path"])
            quarantine = Path(row["saved"])
            if original.exists() and not quarantine.exists():
                if original.resolve(strict=True) != original or _identity(original)[:2] != row["identity"]:
                    raise FileExistsError("原件位置已被占用")
            else:
                if original.exists() or original.is_symlink() or quarantine.resolve(strict=True) != quarantine:
                    raise FileExistsError("原件位置已被占用或恢复副本已改变")
                if _identity(quarantine)[:2] != row["identity"]:
                    raise ValueError("恢复副本已改变")
                quarantine.rename(original)
            row.update(state="available", saved=None)
            write_json(self.originals, originals)
            return self.original(entry_id)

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
                state.update(before=store._entry(link, store._metadata(store._internal)),
                             targetKind="directory" if target.is_dir() else "file",
                             targetIdentity=_identity(target)[:2])
                write_json(intent, state)
            else:
                link = store._resolve(state["before"]["path"])
                if state["status"] == "prepared":
                    kind = state.get("targetKind") or self._descriptor(link)["targetKind"]
                    target = self._bound_target(entry_id, kind)
                    if state.get("targetIdentity") not in (None, _identity(target)[:2]):
                        raise ValueError("迁入的原件绑定已改变")
            if state["status"] == "prepared":
                staging = store.files._private_path("staging", operation)
                if staging.exists():
                    shutil.rmtree(staging) if staging.is_dir() else staging.unlink()
                def verified(identity):
                    store.files.destination(relative)
                    self._bound_target(entry_id, state.get("targetKind", "directory" if target.is_dir() else "file"))
                    state.update(status="verified", verifiedIdentity=identity, skipped=skipped[:256])
                    write_json(intent, state)

                skipped = []
                staged_copy(target, destination, staging, progress, verified, skipped=skipped)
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
            originals = self._originals()
            binding = self._bindings().get(entry_id)
            if isinstance(binding, dict) and binding["identity"] == state.get("targetIdentity"):
                originals[entry_id] = {"path": binding["path"], "identity": state["targetIdentity"],
                                       "kind": state["targetKind"], "state": "available",
                                       "fingerprint": fingerprint(destination), "skipped": state.get("skipped", [])}
                write_json(self.originals, originals)
            link.unlink(missing_ok=True)
            write_json(intent, {**state, "status": "complete", "result": row})
            return row
