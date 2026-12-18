from dataclasses import dataclass
import os
from pathlib import Path
from threading import RLock
from uuid import uuid4

from serpens import AppPaths

from .index_status import index_status
from .mount import read_workspace_id, root_identity, verify_workspace_mount, workspace_marker
from .records import read_json, write_json
from .store import WorkspaceStore


def default_device_dir() -> Path:
    # Keep the 0.3.x data directory for portable profiles and explicit Windows overrides.
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "tagfile"
    return AppPaths("tagfile").app_local_data_dir()


@dataclass(frozen=True)
class Workspace:
    id: str
    root: Path
    directory: str
    identity: tuple[int, int] | None = None

    @property
    def available(self) -> bool:
        try:
            verify_workspace_mount(self.root, self.id, self.identity)
        except (OSError, ValueError):
            return False
        return True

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

    def index_statuses(self):
        with self._lock:
            registered = [(self.get(key), self._stores.get(key)) for key in self._state["workspaces"]]
        return [index_status(workspace, store.search if store else None) for workspace, store in registered]

    def get(self, workspace_id: str) -> Workspace:
        with self._lock:
            row = self._state["workspaces"][workspace_id]
            identity = tuple(row["identity"]) if row.get("identity") is not None else None
            return Workspace(workspace_id, Path(row["root"]), row["directory"], identity)

    def open(
        self, directory: Path, *, rejoin_workspace: str | None = None, locate_workspace: str | None = None,
    ) -> Workspace:
        root = directory.resolve(strict=True)
        if not root.is_dir():
            raise NotADirectoryError(root)
        for parent in root.parents:
            if (parent / ".tagfile" / "workspace.json").is_file():
                raise ValueError("该文件夹已经属于上一级工作空间。")
        manifest = workspace_marker(root)

        with self._lock:
            attached_spaces = self.list()
            if any(attached.root != root and attached.root.is_relative_to(root) for attached in attached_spaces):
                raise ValueError("该文件夹包含已经打开的工作空间。")
            if manifest.exists():
                workspace_id = read_workspace_id(manifest)
            else:
                if rejoin_workspace is not None or locate_workspace is not None:
                    raise ValueError("选择的目录缺少工作空间清单。")
                if any(space.root == root for space in attached_spaces):
                    raise ValueError("该路径的工作空间标识已丢失。")
                workspace_id = str(uuid4())
                write_json(manifest, {"id": workspace_id, "version": 1})
            if locate_workspace is not None and workspace_id != locate_workspace:
                raise ValueError("选择的目录属于其他工作空间。")
            if any(space.root == root and space.id != workspace_id for space in attached_spaces):
                raise ValueError("该路径已登记给其他工作空间。请先重新定位原空间。")
            row = self._state["workspaces"].get(workspace_id)
            retired = self._state.get("retiredRoots", {}).get(workspace_id, [])
            identity = list(root_identity(root))
            if any(Path(prior["path"]) == root or (
                    prior.get("identity") is not None and identity[1] and prior["identity"] == identity)
                   for prior in retired):
                raise ValueError("该目录已被替换。请选择重新加入后使用的工作空间目录。")
            if rejoin_workspace is not None and workspace_id != rejoin_workspace:
                raise ValueError("重新加入的工作空间标识与授权记录不同。")
            if row and Path(row["root"]) != root and self.get(workspace_id).available and rejoin_workspace != workspace_id:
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
            if locate_workspace is None:
                self._state["active"] = workspace_id
            if row and (Path(row["root"]) != root or row.get("identity") != identity):
                self.release_store(workspace_id)
            write_json(self.path, self._state)
            return self.get(workspace_id)

    def locate(self, workspace_id: str, directory: Path) -> Workspace:
        with self._lock:
            self.get(workspace_id)
            return self.open(directory, locate_workspace=workspace_id)

    def activate(self, workspace_id: str, *, allow_offline=False) -> Workspace:
        with self._lock:
            workspace = self.get(workspace_id)
            if not allow_offline and not workspace.available:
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
            self.release_store(workspace_id)
            if self.active_id == workspace_id:
                self._state["active"] = None
            write_json(self.path, self._state)

    def store(self, workspace_id: str) -> WorkspaceStore:
        with self._lock:
            workspace = self.get(workspace_id)
            if not workspace.available:
                self.release_store(workspace_id)
                raise FileNotFoundError("工作空间不在线，或其标识已改变。")
            if workspace_id not in self._stores:
                store = WorkspaceStore(
                    workspace.root, workspace.id, self._state["actor"],
                    self.path.parent / "indexes" / f"{workspace.id}.sqlite3",
                    root_identity=workspace.identity,
                )
                store.files.recover()
                self._stores[workspace_id] = store
            return self._stores[workspace_id]

    def release_store(self, workspace_id: str) -> None:
        with self._lock:
            store = self._stores.pop(workspace_id, None)
            if store is not None:
                store.release()
