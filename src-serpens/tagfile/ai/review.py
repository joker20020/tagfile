"""Device-local candidates and source-aware commits through WorkspaceStore."""

from hashlib import sha256
import json
from uuid import UUID, uuid5

from .extract import ExtractionError, content_digest
from ..workspace.records import read_json, write_json


def fingerprint(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def field_revision(schema):
    return fingerprint(sorted(schema["fields"], key=lambda row: row["id"]))


def public_candidate(row):
    return {key: value for key, value in row.items() if key not in {"expectedRevision", "expectedFields", "analysis", "operationId"}}


def _tag_value(value):
    if not isinstance(value, str) or not (1 <= len(value.strip()) <= 128):
        raise ValueError("标签应包含 1 到 128 个字符。")
    return value.strip()


def _field_name(store, schema, key, value):
    if not any(field["id"] == key and not field["archived"] for field in schema["fields"]):
        raise ValueError("模型建议引用了不存在或已归档的字段。")
    return store.catalog.validate_field(key, value)


def _evidence(candidate, extraction):
    evidence = candidate.evidence
    if extraction.role == "vision":
        image = next((image for image in extraction.images if image["page"] == evidence.page), None)
        if image is None:
            raise ValueError("图像证据页超出输入范围。")
        result = {"page": evidence.page, "excerpt": evidence.excerpt}
        if "timeSeconds" in image:
            result["timeSeconds"] = image["timeSeconds"]
        return result
    segment = next((item for item in extraction.segments if item["segment"] == evidence.segment), None)
    if segment is None or (evidence.page is not None and evidence.page != segment["page"]):
        raise ValueError("文本证据段超出输入范围。")
    snippet = " ".join((evidence.excerpt or "").split())
    if not snippet or snippet not in " ".join(segment["text"].split()):
        raise ValueError("文本证据无法在该段落中定位。")
    return {"page": segment["page"], "segment": segment["segment"], "excerpt": snippet}


def _entry_revision(entry):
    return fingerprint([entry["revision"], entry["id"], entry["kind"], entry["filesystemId"], entry["tags"], entry["fields"]])


class Review:
    def __init__(self, directory, lock, resolve):
        self.directory = directory
        self.lock = lock
        self.resolve = resolve

    def _path(self, workspace_id):
        return self.directory / str(UUID(workspace_id)) / "suggestions.json"

    def state(self, workspace_id):
        path = self._path(workspace_id)
        return read_json(path) if path.exists() else {"rows": {}, "completed": {}}

    def save(self, workspace_id, state):
        write_json(self._path(workspace_id), state)

    def list(self, workspace_id, entry_id=None):
        with self.lock:
            return [public_candidate(row) for row in self.state(workspace_id)["rows"].values()
                    if entry_id in (None, row["entryId"])]

    def add(self, store, state, entry, schema, extraction, result, analysis, source):
        rejected = {fingerprint([row["kind"], row["key"], row["value"]]) for row in state["rows"].values()
                    if row["entryId"] == entry["id"] and row["status"] in {"rejected", "undone"}}
        recorded = []
        skipped = 0
        revision = _entry_revision(entry)
        for candidate in result.items:
            value = candidate.value
            try:
                if candidate.kind == "tag":
                    value = key = _tag_value(value)
                    if value in entry["tags"]:
                        continue
                else:
                    key = candidate.key
                    field = _field_name(store, schema, key, value)
                    if field in entry["fields"] and entry["fields"][field] == value:
                        continue
                evidence = _evidence(candidate, extraction)
                candidate_key = fingerprint([candidate.kind, key, value])
            except (ValueError, OverflowError):
                skipped += 1
                continue
            if candidate_key in rejected:
                continue
            suggestion_id = str(uuid5(UUID(entry["id"]), analysis + revision + candidate_key))
            if suggestion_id in state["rows"]:
                continue
            state["rows"][suggestion_id] = {
                "id": suggestion_id, "workspaceId": store.workspace_id, "entryId": entry["id"],
                "kind": candidate.kind, "key": key, "value": value, "evidence": evidence, "status": "pending",
                "source": {**source, "suggestionId": suggestion_id}, "coverage": extraction.coverage, "analysis": analysis,
                "expectedFields": field_revision(schema), "expectedRevision": revision,
                "operationId": str(uuid5(UUID(suggestion_id), "accept")),
            }
            recorded.append(suggestion_id)
        return recorded, skipped

    def _rebase(self, state, row, before, after):
        expected = _entry_revision(before)
        updated = _entry_revision(after)
        for sibling in state["rows"].values():
            if (sibling["analysis"] == row["analysis"] and sibling["status"] == "pending"
                    and sibling["expectedRevision"] == expected):
                sibling["expectedRevision"] = updated

    def _accept(self, store, state, row, value, automatic):
        for change in store._history(store._internal):
            if change["operationId"] == row["operationId"]:
                row["status"] = "committed"
                row["value"] = change["request"]["change"].get("value", change["request"]["change"].get("tag"))
                self._rebase(state, row, change["before"], change["entry"])
                return
        try:
            entry, path = self.resolve(store, row["entryId"])
            schema = store.catalog.read()
            if (_entry_revision(entry) != row["expectedRevision"] or field_revision(schema) != row["expectedFields"]
                    or content_digest(path) != row["source"]["digest"]):
                raise ValueError("条目、正文或字段定义已改变，请重新分析。")
        except (KeyError, OSError, ValueError) as error:
            row.update(status="stale", error=str(error) if isinstance(error, ExtractionError) else "条目、正文或字段定义已改变，请重新分析。")
            return

        if row["kind"] == "tag":
            value = _tag_value(value)
            if value in entry["tags"]:
                return
            result = store.tag(entry["id"], value, row["operationId"], entry["revision"], source=row["source"])
        else:
            name = _field_name(store, schema, row["key"], value)
            current = entry["fields"].get(name)
            if automatic and current is not None and current != "" and current != []:
                return
            result = store.field(entry["id"], name, value, row["operationId"], entry["revision"], source=row["source"])
        row.update(status="committed", value=value)
        self._rebase(state, row, entry, result)

    def apply_automatically(self, store, state, ids):
        for suggestion_id in ids:
            row = state["rows"][suggestion_id]
            if row["status"] == "pending":
                try:
                    self._accept(store, state, row, row["value"], automatic=True)
                except (ValueError, OSError) as error:
                    row["error"] = str(error)

    def decision(self, store, suggestion_id, action, value=None):
        with self.lock, store._lock:
            state = self.state(store.workspace_id)
            row = state["rows"][suggestion_id]
            if action == "undo" and row["status"] == "committed":
                undo_id = str(uuid5(UUID(row["id"]), "undo"))
                if not any(old["operationId"] == undo_id for old in store._history(store._internal)):
                    entry = store._entry(store.entry_path(row["entryId"]), store._metadata(store._internal))
                    after = store.undo(entry["id"], row["operationId"], undo_id, entry["revision"])
                    self._rebase(state, row, entry, after)
                row["status"] = "undone"
            elif action == "reject" and row["status"] in {"pending", "stale"}:
                row["status"] = "rejected"
            elif action == "accept" and row["status"] == "pending":
                self._accept(store, state, row, row["value"] if value is None else value, automatic=False)
            elif action not in {"undo", "reject", "accept"}:
                raise ValueError("未知的建议操作。")
            self.save(store.workspace_id, state)
            return public_candidate(row)
