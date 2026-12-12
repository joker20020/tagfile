from contextlib import closing
import os
from pathlib import Path, PurePosixPath
import sqlite3
from threading import RLock
from uuid import UUID, uuid5

from .records import read_json, write_json


class WorkspaceStore:
    """Workspace metadata and a disposable index of the observed filesystem."""

    def __init__(self, root: Path, workspace_id: str, actor: str, index_path: Path):
        self.root = root
        self.workspace_id = workspace_id
        self.actor = actor
        self.index_path = index_path
        self._lock = RLock()

    @property
    def _internal(self) -> Path:
        root = self.root / ".tagfile"
        if root.is_symlink() or root.is_junction():
            raise ValueError("工作空间内部目录已被重定向。")
        if read_json(root / "workspace.json")["id"] != self.workspace_id:
            raise ValueError("当前文件夹的工作空间标识已改变。")
        return root

    def _resolve(self, relative: str) -> Path:
        if "\\" in relative or ":" in relative or relative.startswith("/"):
            raise ValueError("不是工作空间的相对路径。")
        result = self.root
        for part in PurePosixPath(relative).parts:
            if part.casefold() in {"..", ".tagfile", ".ts"}:
                raise ValueError("无法浏览此目录。")
            result /= part
            if result.is_symlink() or result.is_junction():
                raise ValueError("请使用外部链接打开此位置。")
        return result

    def _connect(self):
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.index_path)
        connection.execute("CREATE TABLE IF NOT EXISTS files (id TEXT PRIMARY KEY, path TEXT NOT NULL)")
        return connection

    def _history(self, internal: Path) -> list[dict]:
        return [read_json(path) for path in sorted((internal / "history").glob("*/*.json"))]

    def _metadata(self, internal: Path) -> dict[str, dict]:
        values = {
            record["id"]: record
            for path in (internal / "entries").glob("*.json")
            if (record := read_json(path))
        }
        for change in self._history(internal):
            item = change["entry"]
            if item["revision"] > values.get(item["id"], {}).get("revision", 0):
                values[item["id"]] = item
        return values

    def _entry(self, path: Path, metadata: dict[str, dict]) -> dict:
        relative = path.relative_to(self.root).as_posix()
        identity = str(uuid5(UUID(self.workspace_id), relative))
        item = metadata.get(identity, {})
        return {
            "id": identity, "name": path.name, "path": relative, "directory": path.is_dir(),
            "revision": item.get("revision", 0), "tags": item.get("tags", []),
            "fields": item.get("fields", {}),
        }

    def list_entries(self, directory: str, offset: int, limit: int, query: str = "") -> dict:
        if offset < 0 or not 1 <= limit <= 256:
            raise ValueError("页大小必须在 1 到 256 之间。")
        with self._lock:
            current = self._resolve(directory)
            metadata = self._metadata(self._internal)
            pending = [current]
            rows = []
            term = query.strip().casefold()
            while pending:
                parent = pending.pop()
                for path in parent.iterdir():
                    if path.name.casefold() in {".tagfile", ".ts"} or path.is_symlink() or path.is_junction():
                        continue
                    row = self._entry(path, metadata)
                    if term and row["directory"]:
                        pending.append(path)
                    if not term or any(term in value.casefold() for value in (
                        row["path"], *row["tags"], *row["fields"].values(),
                    )):
                        rows.append(row)
            rows.sort(key=lambda item: (not item["directory"], item["path"].casefold(), item["path"]))
            page = rows[offset:offset + limit]
            with closing(self._connect()) as index, index:
                index.executemany(
                    "INSERT OR REPLACE INTO files VALUES (?, ?)",
                    [(item["id"], item["path"]) for item in page],
                )
            return {
                "entries": page, "total": len(rows),
                "nextOffset": offset + limit if offset + limit < len(rows) else None,
            }

    def entry_path(self, entry_id: str) -> Path:
        with self._lock:
            self._internal
            with closing(self._connect()) as index:
                row = index.execute("SELECT path FROM files WHERE id = ?", (entry_id,)).fetchone()
            if row is None:
                raise KeyError(entry_id)
            path = self._resolve(row[0])
            path.stat()
            return path

    def preview(self, entry_id: str) -> str | None:
        path = self.entry_path(entry_id)
        if not path.is_file() or path.suffix.casefold() not in {".txt", ".md", ".log", ".csv", ".json"}:
            return None
        with path.open("rb") as stream:
            return stream.read(8192).decode("utf-8-sig", errors="replace")

    def tag(self, entry_id: str, value: str, operation_id: str, expected: int, *, remove=False) -> dict:
        value = value.strip()
        if not value or len(value) > 128:
            raise ValueError("标签应包含 1 到 128 个字符。")
        return self._commit(entry_id, operation_id, expected, {"tag": value, "remove": remove})

    def field(self, entry_id: str, name: str, value: str, operation_id: str, expected: int) -> dict:
        name = name.strip()
        if not name or len(name) > 128 or len(value) > 4096:
            raise ValueError("字段名称或值超出长度限制。")
        return self._commit(entry_id, operation_id, expected, {"field": name, "value": value})

    def _commit(self, entry_id: str, operation_id: str, expected: int, change: dict) -> dict:
        operation_id = str(UUID(operation_id))
        with self._lock:
            internal = self._internal
            history = self._history(internal)
            request = {"entryId": entry_id, "expectedRevision": expected, "change": change}
            for record in history:
                if record["operationId"] == operation_id:
                    if record["request"] != request:
                        raise ValueError("操作 ID 已用于其他变更。")
                    return record["entry"]
            path = self.entry_path(entry_id)
            entry = self._entry(path, self._metadata(internal))
            if entry["revision"] != expected:
                raise ValueError("条目已被修改，请刷新后重试。")
            if "tag" in change:
                tags = dict.fromkeys(entry["tags"])
                if change["remove"]:
                    tags.pop(change["tag"], None)
                else:
                    tags[change["tag"]] = None
                entry["tags"] = list(tags)
            else:
                entry["fields"][change["field"]] = change["value"]
            entry["revision"] += 1
            sequence = max((item["sequence"] for item in history if item["actor"] == self.actor), default=0) + 1
            record = {
                "actor": self.actor, "sequence": sequence, "workspaceId": self.workspace_id,
                "operationId": operation_id, "request": request, "entry": entry,
            }
            write_json(internal / "history" / self.actor / f"{sequence:020}.json", record)
            write_json(internal / "entries" / f"{entry_id}.json", entry)
            return entry

    def open_entry(self, entry_id: str) -> None:
        path = self.entry_path(entry_id)
        if path.is_dir():
            raise ValueError("请在文件列表中进入目录。")
        os.startfile(path)
