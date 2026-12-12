from dataclasses import dataclass
import os
from pathlib import Path
from threading import RLock
from uuid import UUID, uuid4

from .records import read_json, write_json
from .store import WorkspaceStore


def default_device_dir() -> Path:
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "tagfile"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "tagfile"


@dataclass(frozen=True)
class Workspace:
    id: str
    root: Path
    directory: str

    @property
    def available(self) -> bool:
        return self.root.is_dir()

    def view(self) -> dict:
        return {
            "id": self.id, "path": str(self.root), "name": self.root.name or str(self.root),
            "available": self.available, "directory": self.directory,
        }


class WorkspaceRegistry:
    """Device-local roots and view state, keyed by the portable workspace IDs."""

    def __init__(self, device_dir: Path):
        self.path = device_dir / "workspaces.json"
        self._lock = RLock()
        self._state = read_json(self.path) if self.path.exists() else {
            "actor": str(uuid4()), "active": None, "workspaces": {},
        }
        self._stores: dict[str, WorkspaceStore] = {}

    @property
    def active_id(self) -> str | None:
        return self._state["active"]

    def list(self) -> list[Workspace]:
        with self._lock:
            return [self.get(key) for key in self._state["workspaces"]]

    def get(self, workspace_id: str) -> Workspace:
        with self._lock:
            row = self._state["workspaces"][workspace_id]
            return Workspace(workspace_id, Path(row["root"]), row["directory"])

    def open(self, directory: Path, *, rejoin_workspace: str | None = None) -> Workspace:
        root = directory.resolve(strict=True)
        if not root.is_dir():
            raise NotADirectoryError(root)
        for parent in root.parents:
            if (parent / ".tagfile" / "workspace.json").is_file():
                raise ValueError("该文件夹已经属于上一级工作空间。")
        internal = root / ".tagfile"
        if internal.is_symlink() or internal.is_junction():
            raise ValueError("该目录中的 .tagfile 指向其他位置。")
        manifest = internal / "workspace.json"

        with self._lock:
            attached_spaces = self.list()
            if any(attached.root != root and attached.root.is_relative_to(root) for attached in attached_spaces):
                raise ValueError("该文件夹包含已经打开的工作空间。")
            if manifest.exists():
                data = read_json(manifest)
                if data["version"] != 1:
                    raise ValueError("工作空间格式版本不受支持。")
                workspace_id = str(UUID(data["id"]))
            else:
                if rejoin_workspace is not None:
                    raise ValueError("重新加入的目录缺少工作空间清单。")
                if any(space.root == root for space in self.list()):
                    raise ValueError("该路径的工作空间标识已丢失。")
                workspace_id = str(uuid4())
                write_json(manifest, {"id": workspace_id, "version": 1})
            row = self._state["workspaces"].get(workspace_id)
            retired = self._state.get("retiredRoots", {}).get(workspace_id, [])
            info = root.stat()
            identity = [info.st_dev, info.st_ino]
            if any(Path(prior["path"]) == root or (
                    prior.get("identity") is not None and info.st_ino and prior["identity"] == identity)
                   for prior in retired):
                raise ValueError("该目录已被替换。请选择重新加入后使用的工作空间目录。")
            if rejoin_workspace is not None and workspace_id != rejoin_workspace:
                raise ValueError("重新加入的工作空间标识与授权记录不同。")
            if row and Path(row["root"]) != root and Path(row["root"]).is_dir() and rejoin_workspace != workspace_id:
                raise ValueError("同一工作空间已在另一个位置打开。")
            if rejoin_workspace == workspace_id and row and Path(row["root"]) != root:
                previous_root = Path(row["root"])
                prior_identity = row.get("identity")
                if previous_root.is_dir():
                    previous = previous_root.stat()
                    prior_identity = [previous.st_dev, previous.st_ino]
                self._state.setdefault("retiredRoots", {}).setdefault(workspace_id, []).append(
                    {"path": str(previous_root), "identity": prior_identity},
                )
            self._state["workspaces"][workspace_id] = {
                "root": str(root), "directory": row["directory"] if row and rejoin_workspace is None else "",
                "identity": identity,
            }
            self._state["active"] = workspace_id
            if row and Path(row["root"]) != root:
                self._stores.pop(workspace_id, None)
            write_json(self.path, self._state)
            return self.get(workspace_id)

    def activate(self, workspace_id: str) -> Workspace:
        with self._lock:
            workspace = self.get(workspace_id)
            if not workspace.available:
                raise FileNotFoundError(workspace.root)
            self._state["active"] = workspace_id
            write_json(self.path, self._state)
            return workspace

    def remember(self, workspace_id: str, directory: str) -> None:
        with self._lock:
            row = self._state["workspaces"][workspace_id]
            if row["directory"] != directory:
                row["directory"] = directory
                write_json(self.path, self._state)

    def forget(self, workspace_id: str) -> None:
        with self._lock:
            del self._state["workspaces"][workspace_id]
            self._stores.pop(workspace_id, None)
            if self.active_id == workspace_id:
                self._state["active"] = None
            write_json(self.path, self._state)

    def store(self, workspace_id: str) -> WorkspaceStore:
        with self._lock:
            workspace = self.get(workspace_id)
            if workspace_id not in self._stores:
                store = WorkspaceStore(
                    workspace.root, workspace.id, self._state["actor"],
                    self.path.parent / "indexes" / f"{workspace.id}.sqlite3",
                )
                if workspace.available:
                    store.files.recover()
                self._stores[workspace_id] = store
            return self._stores[workspace_id]
