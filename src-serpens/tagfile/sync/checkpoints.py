from hashlib import sha256
from uuid import UUID, uuid4, uuid5

from cryptography.exceptions import InvalidSignature

from ..workspace.records import read_json, write_json
from .identity import canonical, verify
from .membership import uuid_string
from .transfer import validate_manifest, validate_digest


MAX_SEQUENCE = 2**53 - 1
RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$",
            *(f"{prefix}{index}" for prefix in ("COM", "LPT") for index in "123456789¹²³")}


def validate_path(value, *, empty=False):
    if not isinstance(value, str) or len(value) > 32_000:
        raise ValueError("同步路径无效")
    if value == "" and empty:
        return value
    for part in value.split("/"):
        if (not part or len(part.encode("utf-16-le", errors="strict")) > 510
                or part.casefold().startswith(".tagfile-writing-")
                or part.casefold() in {".", "..", ".tagfile", ".ts"}
                or part.endswith((".", " ")) or part.split(".")[0].upper() in RESERVED
                or any(char in '<>:"|?*\\' or ord(char) < 32 for char in part)):
            raise ValueError("同步路径包含保留或无效的名称")
    return value


def validate_link(value, entry_id):
    if (not isinstance(value, dict) or set(value) != {"version", "entryId", "targetKind", "name"}
            or value["version"] != 1 or value["entryId"] != entry_id
            or value["targetKind"] not in {"directory", "file"}
            or "/" in validate_path(value["name"])):
        raise ValueError("同步链接描述无效")


def schema_id(workspace_id):
    return str(uuid5(UUID(workspace_id), "tagfile:catalog"))


def validate_catalog(key, value):
    if not isinstance(value, list) or len(value) > 4096 or len(canonical(value)) > 1_000_000:
        raise ValueError("空间标签库或字段定义超出限制")
    for row in value:
        if not isinstance(row, dict):
            raise ValueError("空间标签库格式无效")
        if key == "catalog:groups":
            if (not isinstance(row.get("title"), str) or not isinstance(row.get("children"), list)
                    or any(not isinstance(tag, dict) or not isinstance(tag.get("title"), str)
                           for tag in row["children"])):
                raise ValueError("标签组格式无效")
        elif (not isinstance(row.get("id"), str) or not isinstance(row.get("name"), str)
              or row.get("type") not in {"text", "number", "bool", "date", "enum", "multi"}
              or type(row.get("archived")) is not bool or not isinstance(row.get("options"), list)
              or not isinstance(row.get("aliases", []), list)
              or any(not isinstance(item, str) for item in row["options"] + row.get("aliases", []))):
            raise ValueError("字段定义格式无效")


def validate_changes(changes, entry_id, workspace_id):
    if not isinstance(changes, dict) or not 0 < len(changes) <= 8192:
        raise ValueError("同步变更格式无效")
    for key, value in changes.items():
        if entry_id == schema_id(workspace_id):
            if key not in {"catalog:groups", "catalog:fields"}:
                raise ValueError("空间标签库变更格式无效")
            validate_catalog(key, value)
        elif key == "path":
            validate_path(value)
        elif key in {"directory", "deleted"} or key.startswith("tag:"):
            if type(value) is not bool or (key.startswith("tag:") and not 0 < len(key[4:]) <= 1024):
                raise ValueError("同步条目格式无效")
        elif key == "kind":
            if value not in {"entry", "link"}:
                raise ValueError("同步条目类型无效")
        elif key == "link":
            if value is not None:
                validate_link(value, entry_id)
        elif key == "content":
            if value is not None:
                validate_manifest(value)
        elif key.startswith("field:"):
            if (not 0 < len(key[6:]) <= 1024 or not isinstance(value, list)
                    or len(value) != 2 or type(value[0]) is not bool
                    or len(canonical(value[1])) > 32_768):
                raise ValueError("同步字段值无效")
        elif key == "sources":
            if not isinstance(value, dict) or len(canonical(value)) > 256_000:
                raise ValueError("同步来源信息无效")
        else:
            raise ValueError("同步变更字段无效")


def observed(record, frontier):
    return frontier.get(record["actor"], 0) >= record["sequence"]


class Journal:
    def __init__(self, path, workspace_id, device):
        self.path = path
        self.workspace_id = workspace_id
        self.device = device
        state = read_json(path) if path.exists() else {"changes": [], "captured": []}
        self.envelopes = state["changes"]
        self.captured = set(state["captured"])
        self.dots = {(e["value"]["actor"], e["value"]["sequence"]): e for e in self.envelopes}
        self.operations = {e["value"]["operationId"]: e for e in self.envelopes}

    def save(self):
        write_json(self.path, {"changes": self.envelopes, "captured": sorted(self.captured)})

    def ready(self):
        frontier = {}
        ready = []
        waiting = self.envelopes[:]
        while waiting:
            remaining = []
            for envelope in waiting:
                record = envelope["value"]
                actor, sequence = record["actor"], record["sequence"]
                if sequence == frontier.get(actor, 0) + 1 and all(
                        frontier.get(author, 0) >= count for author, count in record["seen"].items()):
                    ready.append(envelope)
                    frontier[actor] = sequence
                else:
                    remaining.append(envelope)
            if len(remaining) == len(waiting):
                break
            waiting = remaining
        return frontier, ready

    def append(self, entry_id, changes, operation=None):
        frontier, _ = self.ready()
        record = {
            "workspaceId": self.workspace_id, "entryId": uuid_string(entry_id),
            "actor": self.device.device_id, "sequence": frontier.get(self.device.device_id, 0) + 1,
            "operationId": operation or str(uuid4()), "seen": frontier, "changes": changes,
        }
        validate_changes(changes, entry_id, self.workspace_id)
        self._add({"value": record, "signature": self.device.sign(record)})

    def receive(self, envelope, membership):
        record = envelope["value"]
        actor = validate_digest(record["actor"])
        sequence = record["sequence"]
        operation = uuid_string(record["operationId"])
        entry = uuid_string(record["entryId"])
        seen = record["seen"]
        if (record["workspaceId"] != self.workspace_id or type(sequence) is not int
                or not 1 <= sequence <= MAX_SEQUENCE or not isinstance(seen, dict) or len(seen) > 128
                or seen.get(actor, 0) != sequence - 1):
            raise ValueError("同步版本无效")
        grants = membership["value"]
        for author, count in seen.items():
            if author not in grants["members"] or type(count) is not int or not 1 <= count <= MAX_SEQUENCE:
                raise ValueError("同步版本前沿无效")
        existing = self.dots.get((actor, sequence))
        if existing is not None:
            if existing != envelope:
                raise ValueError("同一设备序号出现不同变更")
            return
        if operation in self.operations:
            raise ValueError("同一操作 ID 已用于其他变更")
        certificate = grants["members"].get(actor)
        if actor == self.device.device_id or certificate is None or sequence > grants["revoked"].get(actor, MAX_SEQUENCE):
            raise PermissionError("变更作者无权发布当前版本")
        validate_changes(record["changes"], entry, self.workspace_id)
        try:
            verify(certificate, record, envelope["signature"])
        except InvalidSignature as error:
            raise ValueError("变更签名校验失败") from error
        self._add(envelope)

    def _add(self, envelope):
        record = envelope["value"]
        self.envelopes.append(envelope)
        self.dots[(record["actor"], record["sequence"])] = envelope
        self.operations[record["operationId"]] = envelope


def checkpoint(frontier, envelopes):
    digest = sha256()
    for signature in sorted(envelope["signature"] for envelope in envelopes
                            if observed(envelope["value"], frontier)):
        digest.update(signature.encode("ascii"))
    return {"frontier": frontier, "digest": digest.hexdigest()}


def acknowledgement(journal, membership):
    frontier, _ = journal.ready()
    value = {"workspaceId": journal.workspace_id, "actor": journal.device.device_id,
             "membershipVersion": membership["value"]["version"], "frontier": frontier}
    return {"value": value, "signature": journal.device.sign(value)}


def validate_acknowledgement(envelope, actor, membership):
    value = envelope["value"]
    grants = membership["value"]
    frontier = value["frontier"]
    if (actor not in grants["members"] or actor in grants["revoked"] or value["actor"] != actor
            or value["membershipVersion"] != grants["version"] or value["workspaceId"] != grants["workspaceId"]
            or not isinstance(frontier, dict) or len(frontier) > len(grants["members"])
            or any(author not in grants["members"] or type(count) is not int
                   or not 0 < count <= MAX_SEQUENCE for author, count in frontier.items())):
        raise ValueError("设备接收确认无效")
    try:
        verify(grants["members"][actor], value, envelope["signature"])
    except InvalidSignature as error:
        raise ValueError("设备接收确认签名无效") from error
