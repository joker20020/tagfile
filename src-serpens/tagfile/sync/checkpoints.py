from hashlib import sha256
from uuid import UUID, uuid4, uuid5

from cryptography.exceptions import InvalidSignature

from ..workspace.records import read_json, write_json
from .identity import canonical, verify
from .membership import active, uuid_string, validate, writer_state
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
        elif key == "description":
            if not isinstance(value, str) or len(canonical(value)) > 256_000:
                raise ValueError("同步描述格式无效或超出限制")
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


def dot_key(record):
    return f'{record["actor"]}/{record["sequence"]}'


def retired_header(envelope):
    return {"value": {key: value for key, value in envelope["value"].items() if key != "changes"},
            "signature": envelope["signature"]}


def header_digest(envelope):
    return sha256(canonical(retired_header(envelope))).hexdigest()


def dominates(frontier, reference):
    return all(frontier.get(author, 0) >= sequence for author, sequence in reference.items())


def issue_retirement(device, entry_id, first_seen, collected_at, retention, frontier, envelopes,
                     membership, confirmations):
    value = {
        "entryId": entry_id, "firstSeen": first_seen, "collectedAt": collected_at,
        "retention": retention, "frontier": frontier, "membership": membership, "confirmations": confirmations,
        "records": {dot_key(envelope["value"]): header_digest(envelope) for envelope in envelopes},
    }
    return {"value": value, "signature": device.sign(value)}


def validate_retirement(envelope, membership):
    entry = envelope["value"]
    grants = membership["value"]
    owner = grants["owner"]
    certificate = grants["members"][owner]
    uuid_string(entry["entryId"])
    signed_membership = entry["membership"]
    retired_grants = validate(signed_membership, certificate, grants["workspaceId"])
    epoch = retired_grants["version"]
    if (epoch > grants["version"] or (epoch == grants["version"] and signed_membership != membership)
            or entry["entryId"] == schema_id(grants["workspaceId"])):
        raise ValueError("墓碑清理使用了无效的空间成员名单")
    first_seen, collected, retention = (entry[key] for key in ("firstSeen", "collectedAt", "retention"))
    if (any(type(value) is not int or value < 0 for value in (first_seen, collected, retention))
            or collected - first_seen < retention):
        raise ValueError("墓碑保留期无效")
    frontier = entry["frontier"]
    records = entry["records"]
    writers = writer_state(retired_grants)["writers"]
    if (not isinstance(frontier, dict) or not frontier or len(frontier) > len(writers)
            or any(author not in writers or type(sequence) is not int or not 0 < sequence <= MAX_SEQUENCE
                   for author, sequence in frontier.items())
            or not isinstance(records, dict) or not 0 < len(records) <= 20_000):
        raise ValueError("墓碑清理前沿无效")
    for dot, digest in records.items():
        author, separator, sequence = dot.partition("/")
        if (not separator or author not in frontier or not sequence.isascii() or not sequence.isdecimal()
                or len(sequence) > 16 or not 0 < int(sequence) <= frontier[author]):
            raise ValueError("墓碑历史标识无效")
        validate_digest(digest)
    confirmations = entry["confirmations"]
    if set(confirmations) != {peer for peer in retired_grants["members"] if active(signed_membership, peer)}:
        raise ValueError("仍有在册成员未确认墓碑")
    for peer, confirmation in confirmations.items():
        validate_acknowledgement(confirmation, peer, signed_membership)
        if not dominates(confirmation["value"]["frontier"], frontier):
            raise ValueError("仍有在册成员未确认墓碑前沿")
    try:
        verify(certificate, entry, envelope["signature"])
    except InvalidSignature as error:
        raise ValueError("墓碑清理签名无效") from error
    return entry


class Journal:
    def __init__(self, path, workspace_id, device, membership=None, *, empty=False):
        self.path = path
        self.workspace_id = workspace_id
        self.device = device
        state = read_json(path) if path.exists() and not empty else {"changes": [], "captured": []}
        writers = writer_state(membership["value"]) if membership else {"actors": {}, "sealed": {}}
        self.actor = writers["actors"].get(device.device_id, device.device_id)
        self.sealed = writers["sealed"]
        self.envelopes = state["changes"]
        self.captured = set(state["captured"])
        self.retirements = state.get("retirements", {})
        self._index()

    def _index(self):
        self.dots = {(e["value"]["actor"], e["value"]["sequence"]): e for e in self.envelopes}
        self.operations = {e["value"]["operationId"]: e for e in self.envelopes}

    def save(self):
        write_json(self.path, {"changes": self.envelopes, "captured": sorted(self.captured),
                               "retirements": self.retirements})

    def ready(self):
        frontier = {}
        ready = []
        waiting = self.envelopes[:]
        while waiting:
            remaining = []
            for envelope in waiting:
                record = envelope["value"]
                actor, sequence = record["actor"], record["sequence"]
                if sequence > self.sealed.get(actor, MAX_SEQUENCE):
                    continue
                if sequence == frontier.get(actor, 0) + 1 and all(
                        frontier.get(author, 0) >= min(count, self.sealed.get(author, MAX_SEQUENCE))
                        for author, count in record["seen"].items()):
                    ready.append(envelope)
                    frontier[actor] = sequence
                else:
                    remaining.append(envelope)
            if len(remaining) == len(waiting):
                break
            waiting = remaining
        return frontier, ready

    def live(self):
        _, ready = self.ready()
        return [envelope for envelope in ready if envelope["value"]["entryId"] not in self.retirements
                and all(count <= self.sealed.get(author, MAX_SEQUENCE)
                        for author, count in envelope["value"]["seen"].items())]

    def retire(self, envelope, membership):
        retirement = validate_retirement(envelope, membership)
        entry_id = retirement["entryId"]
        existing = self.retirements.get(entry_id)
        if existing is not None:
            if existing != envelope:
                raise ValueError("条目墓碑已用不同检查点清理")
            return
        updated = []
        for change in self.envelopes:
            record = change["value"]
            digest = retirement["records"].get(dot_key(record))
            if digest is not None:
                if record["entryId"] != entry_id or header_digest(change) != digest:
                    raise ValueError("墓碑历史摘要与本地记录不一致")
                change = retired_header(change)
            updated.append(change)
        self.envelopes = updated
        self.retirements[entry_id] = envelope
        self._index()

    def append(self, entry_id, changes, operation=None):
        frontier, _ = self.ready()
        record = {
            "workspaceId": self.workspace_id, "entryId": uuid_string(entry_id),
            "actor": self.actor, "sequence": frontier.get(self.actor, 0) + 1,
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
        writers = writer_state(grants)
        for author, count in seen.items():
            if author not in writers["writers"] or type(count) is not int or not 1 <= count <= MAX_SEQUENCE:
                raise ValueError("同步版本前沿无效")
        retirement = self.retirements.get(entry)
        digest = retirement["value"]["records"].get(dot_key(record)) if retirement else None
        full = "changes" in record
        if digest is not None and header_digest(envelope) != digest:
            raise ValueError("退役变更历史与墓碑清理摘要不一致")
        if not full and digest is None:
            raise ValueError("退役变更缺少已签名的墓碑清理证明")
        stored = retired_header(envelope) if digest is not None else envelope
        existing = self.dots.get((actor, sequence))
        certificate = grants["members"].get(writers["writers"].get(actor))
        if certificate is None or sequence > writers["sealed"].get(actor, MAX_SEQUENCE):
            raise PermissionError("变更作者无权发布当前版本")
        if existing is not None:
            if existing != stored:
                raise ValueError("同一设备序号出现不同变更")
            if full and digest is not None:
                try:
                    verify(certificate, record, envelope["signature"])
                except InvalidSignature as error:
                    raise ValueError("变更签名校验失败") from error
            return
        if operation in self.operations:
            raise ValueError("同一操作 ID 已用于其他变更")
        if full:
            validate_changes(record["changes"], entry, self.workspace_id)
            try:
                verify(certificate, record, envelope["signature"])
            except InvalidSignature as error:
                raise ValueError("变更签名校验失败") from error
        self._add(stored)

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


def acknowledgement(journal, membership, bootstrap_token=None):
    frontier, _ = journal.ready()
    value = {"workspaceId": journal.workspace_id, "actor": journal.device.device_id,
             "membershipVersion": membership["value"]["version"], "frontier": frontier}
    if bootstrap_token is not None:
        value["bootstrapToken"] = bootstrap_token
    return {"value": value, "signature": journal.device.sign(value)}


def validate_acknowledgement(envelope, actor, membership):
    value = envelope["value"]
    grants = membership["value"]
    frontier = value["frontier"]
    writers = writer_state(grants)["writers"]
    if (actor not in grants["members"] or actor in grants["revoked"] or value["actor"] != actor
            or value["membershipVersion"] != grants["version"] or value["workspaceId"] != grants["workspaceId"]
            or not isinstance(frontier, dict) or len(frontier) > len(writers)
            or any(author not in writers or type(count) is not int
                   or not 0 < count <= MAX_SEQUENCE for author, count in frontier.items())):
        raise ValueError("设备接收确认无效")
    try:
        verify(grants["members"][actor], value, envelope["signature"])
    except InvalidSignature as error:
        raise ValueError("设备接收确认签名无效") from error
