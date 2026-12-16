from contextlib import closing
from pathlib import Path, PurePosixPath
import sqlite3
from threading import RLock
from uuid import UUID, uuid4, uuid5

from ..catalog.compat import Sidecar, filename_tags, tagged_name, transfer_sidecar
from ..catalog.schema import Catalog
from ..catalog.search import matches
from ..platform.files import open_default, preview_text
from .files import FileManager, list_attributes
from .links import Links
from .mount import verify_workspace_mount
from .records import read_json, write_json


class WorkspaceStore:
    """Workspace metadata and a disposable index of the observed filesystem."""

    def __init__(self, root: Path, workspace_id: str, actor: str, index_path: Path, *, root_identity=None):
        self.root = root
        self.workspace_id = workspace_id
        self.actor = actor
        self.index_path = index_path
        self.root_identity = root_identity
        self._released = False
        self._lock = RLock()
        self.files = FileManager(self)
        self.links = Links(self)

    @property
    def catalog(self):
        return Catalog(self._internal)

    @property
    def _internal(self) -> Path:
        if self._released:
            raise FileNotFoundError("工作空间连接已释放。")
        return verify_workspace_mount(self.root, self.workspace_id, self.root_identity)

    def release(self) -> None:
        self._released = True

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

    def _entry(self, path: Path, metadata: dict[str, dict], *, listing=False) -> dict:
        relative = path.relative_to(self.root).as_posix()
        stat = path.stat()
        filesystem_id = f"{stat.st_dev}:{stat.st_ino}" if stat.st_ino else None
        identity = str(uuid5(UUID(self.workspace_id), relative))
        item = next((row for row in metadata.values() if row["path"] == relative and not row.get("deleted")), {})
        if not item and filesystem_id and stat.st_nlink <= 1:
            candidates = [row for row in metadata.values() if row.get("filesystemId") == filesystem_id
                          and not row.get("deleted") and not (self.root / row["path"]).exists()]
            if len(candidates) == 1:
                item = candidates[0]
        directory = path.is_dir()
        kind = "entry"
        target_kind = None
        if not directory and path.suffix.casefold() == ".taglink":
            try:
                descriptor = self.links._descriptor(path)
                identity = str(UUID(descriptor["entryId"]))
                kind = "link"
                target_kind = descriptor["targetKind"]
            except (KeyError, ValueError):
                pass
        if not item and identity in metadata:
            identity = str(uuid5(UUID(identity), filesystem_id or relative))
        settings = self.catalog.format_for(relative)
        _, embedded = filename_tags(path.name, delimiter=settings["delimiter"], prefix=settings["prefix"])
        sidecar = Sidecar(path)
        description = ""
        try:
            alternate = sidecar.tags() if kind != "link" else []
            description = sidecar.read().get("description", "") if kind != "link" else ""
        except ValueError:
            alternate = []
        external_tags = list(dict.fromkeys([*embedded, *alternate]))
        known = set(item.get("externalTags", []))
        if "externalTags" in item:
            tags = [tag for tag in item["tags"] if tag not in known or tag in external_tags]
            tags.extend(tag for tag in external_tags if tag not in known)
        else:
            tags = [*item.get("tags", []), *external_tags]
        return {
            "id": item.get("id", identity), "name": path.name, "path": relative, "directory": directory,
            "revision": item.get("revision", 0), "tags": list(dict.fromkeys(tags)),
            "fields": self.catalog.display_fields(item.get("fields", {})), "kind": kind, "filesystemId": filesystem_id,
            "sources": {key: value.copy() for key, value in item.get("sources", {}).items()},
            "externalTags": external_tags, "description": description if isinstance(description, str) else "",
            "targetKind": target_kind,
            **(list_attributes(stat, directory) if listing else {}),
        }

    def list_entries(self, directory: str, offset: int, limit: int, query: str = "", *, recursive=False,
                     virtual=()) -> dict:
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
                    row = self._entry(path, metadata, listing=True)
                    if (term or recursive) and row["directory"]:
                        pending.append(path)
                    if not term or matches(row, query):
                        rows.append(row)
            observed = {row["path"] for row in rows}
            for row in virtual:
                relative = PurePosixPath(row["path"])
                scope = PurePosixPath(directory)
                inside = relative.is_relative_to(scope) if term or recursive else relative.parent == scope
                if row["path"] not in observed and inside and (not term or matches(row, query)):
                    rows.append(row)
            rows.sort(key=lambda item: (not item["directory"], item["path"].casefold(), item["path"]))
            page = rows[offset:offset + limit]
            folder = self._entry(current, metadata) if current != self.root else None
            with closing(self._connect()) as index, index:
                index.executemany(
                    "INSERT OR REPLACE INTO files VALUES (?, ?)",
                    [(item["id"], item["path"]) for item in page + ([folder] if folder else [])],
                )
            return {
                "entries": page, "total": len(rows), "directoryId": folder["id"] if folder else "",
                "nextOffset": offset + limit if offset + limit < len(rows) else None,
            }

    def rescan(self, progress):
        with self._lock:
            offset, total = 0, 0
            while offset is not None:
                page = self.list_entries("", offset, 256, recursive=True)
                progress(min(offset + 256, page["total"]), page["total"])
                total = page["total"]
                offset = page["nextOffset"]
            return {"entries": total}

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
        return preview_text(self.entry_path(entry_id))

    def preview_path(self, entry_id: str, relative: str) -> Path:
        with self._lock:
            path = self.entry_path(entry_id)
            if relative or path.suffix.casefold() == ".taglink":
                return self.links.preview_path(entry_id, relative)
            return path

    def tag(self, entry_id: str, value: str, operation_id: str, expected: int, *, remove=False, source=None) -> dict:
        value = value.strip()
        if not value or len(value) > 128:
            raise ValueError("标签应包含 1 到 128 个字符。")
        return self._commit(entry_id, operation_id, expected, {"tag": value, "remove": remove}, source=source)

    def tags(self, entry_id, values, operation_id, expected, *, remove=False):
        values = [value.strip() for value in values if value.strip()]
        if not values or any(len(value) > 128 for value in values):
            raise ValueError("标签应包含 1 到 128 个字符。")
        return self._commit(entry_id, operation_id, expected, {"tags": values, "remove": remove})

    def field(self, entry_id: str, name: str, value, operation_id: str, expected: int, *, source=None) -> dict:
        name = name.strip()
        if not name or len(name) > 128:
            raise ValueError("字段名称或值超出长度限制。")
        with self._lock:
            name = self.catalog.validate_field(name, value)
            return self._commit(entry_id, operation_id, expected, {"field": name, "value": value}, source=source)

    def remember(self, identity, path):
        with closing(self._connect()) as index, index:
            index.execute("INSERT OR REPLACE INTO files VALUES (?, ?)", (identity, path))

    def observe(self, path):
        row = self._entry(path, self._metadata(self._internal))
        self.remember(row["id"], row["path"])
        return row

    def record(self, entry, request, operation_id, before=None):
        operation_id = str(UUID(operation_id))
        with self._lock:
            internal = self._internal
            history = self._history(internal)
            for previous in history:
                if previous["operationId"] == operation_id:
                    if previous["request"] != request:
                        raise ValueError("操作 ID 已用于其他变更。")
                    return previous["entry"]
            entry = {**entry, "revision": entry["revision"] + 1}
            sequence = max((item["sequence"] for item in history if item["actor"] == self.actor), default=0) + 1
            record = {
                "actor": self.actor, "sequence": sequence, "workspaceId": self.workspace_id,
                "operationId": operation_id, "request": request, "before": before, "entry": entry,
            }
            write_json(internal / "history" / self.actor / f"{sequence:020}.json", record)
            write_json(internal / "entries" / f"{entry['id']}.json", entry)
            return entry

    def relocate_children(self, source, destination, *, copying):
        for row in self._metadata(self._internal).values():
            if row.get("deleted") or not row["path"].startswith(source + "/"):
                continue
            new_path = destination + row["path"][len(source):]
            identity = str(uuid4()) if copying else row["id"]
            self.record({**row, "id": identity, "path": new_path}, {"parentRelocation": source}, str(uuid4()), None if copying else row)
            self.remember(identity, new_path)

    def undo(self, entry_id, old_id, operation_id, expected):
        with self._lock:
            original = next(row for row in self._history(self._internal) if row["operationId"] == old_id)
            path = self.entry_path(entry_id)
            entry = self._entry(path, self._metadata(self._internal))
            if original["entry"]["id"] != entry_id or entry["revision"] != expected:
                raise ValueError("条目已被修改，无法直接撤销")
            before = original["before"]
            request = original["request"]
            if "source" in request:
                change = request["change"]
                group = "tags" if "tag" in change else "fields"
                key = change.get("tag", change.get("field"))
                sources = entry["sources"].get(group, {}).copy()
                if sources.get(key) != request["source"]:
                    raise ValueError("该属性已被修改，无法撤销模型结果")
                sources.pop(key)
                previous_source = before.get("sources", {}).get(group, {}).get(key)
                if previous_source:
                    sources[key] = previous_source
                result = {**entry, "sources": {**entry["sources"], group: sources}}
                if group == "tags":
                    result["tags"] = [tag for tag in entry["tags"] if tag != key or tag in before["tags"]]
                else:
                    result["fields"] = entry["fields"].copy()
                    if key in before["fields"]:
                        result["fields"][key] = before["fields"][key]
                    else:
                        result["fields"].pop(key, None)
            else:
                if expected != original["entry"]["revision"] or before is None:
                    raise ValueError("条目已被修改，无法直接撤销")
                result = {**entry, "fields": before["fields"], "tags": before["tags"],
                          "sources": before.get("sources", {})}
            if result["tags"] != entry["tags"]:
                self._project_tags(path, result)
            return self.record(result, {"undo": old_id}, operation_id, entry)

    def _commit(self, entry_id: str, operation_id: str, expected: int, change: dict, *, source=None) -> dict:
        operation_id = str(UUID(operation_id))
        with self._lock:
            internal = self._internal
            history = self._history(internal)
            request = {"entryId": entry_id, "expectedRevision": expected, "change": change}
            if source is not None:
                request["source"] = source
            for record in history:
                if record["operationId"] == operation_id:
                    if record["request"] != request:
                        raise ValueError("操作 ID 已用于其他变更。")
                    return record["entry"]
            path = self.entry_path(entry_id)
            entry = self._entry(path, self._metadata(internal))
            before = {**entry, "fields": entry["fields"].copy(), "tags": entry["tags"][:],
                      "sources": {key: value.copy() for key, value in entry["sources"].items()}}
            if entry["revision"] != expected:
                raise ValueError("条目已被修改，请刷新后重试。")
            if change.get("clear"):
                entry["tags"] = []
                entry["sources"].pop("tags", None)
                self._project_tags(path, entry)
            elif "tag" in change or "tags" in change:
                tags = dict.fromkeys(entry["tags"])
                sources = entry["sources"].setdefault("tags", {})
                for label in change.get("tags", [change.get("tag")]):
                    if change["remove"]:
                        tags.pop(label, None)
                    else:
                        tags[label] = None
                    if source is None or change["remove"]:
                        sources.pop(label, None)
                    else:
                        sources[label] = source
                entry["tags"] = list(tags)
                self._project_tags(path, entry)
            else:
                entry["fields"][change["field"]] = change["value"]
                sources = entry["sources"].setdefault("fields", {})
                if source is None:
                    sources.pop(change["field"], None)
                else:
                    sources[change["field"]] = source
            committed = self.record(entry, request, operation_id, before)
            if "tag" in change or "tags" in change:
                self.catalog.collect(committed["tags"])
            return committed

    def _project_tags(self, path, entry):
        settings = self.catalog.format_for(entry["path"])
        if entry["kind"] == "link":
            return
        if settings["mode"] == "sidecar" or (entry["directory"] and settings["mode"] == "filename"):
            Sidecar(path).write(entry["tags"])
            entry["externalTags"] = entry["tags"][:]
        elif settings["mode"] == "filename":
            name = tagged_name(path.name, entry["tags"], delimiter=settings["delimiter"], prefix=settings["prefix"])
            destination = path.with_name(name)
            if destination != path:
                if destination.exists():
                    raise FileExistsError(destination)
                transfer_sidecar(path, destination, copying=False, check_only=True)
                path.rename(destination)
                transfer_sidecar(path, destination, copying=False)
                entry.update(name=name, path=destination.relative_to(self.root).as_posix())
                self.remember(entry["id"], entry["path"])
            entry["externalTags"] = entry["tags"][:]

    def open_entry(self, entry_id: str) -> None:
        path = self.entry_path(entry_id)
        if path.suffix.casefold() == ".taglink":
            path = self.links.target(entry_id)
        elif path.is_dir():
            raise ValueError("请在文件列表中进入目录。")
        open_default(path)
