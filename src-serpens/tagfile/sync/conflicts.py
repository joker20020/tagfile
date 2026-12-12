from pathlib import PurePosixPath
from uuid import UUID, uuid5

from .merge import candidate_id, choices, observes


def _conflict(workspace, entry, key, candidates):
    identities = ",".join(item["id"] for item in candidates)
    identifier = str(uuid5(UUID(workspace), f"{entry}/{key}/{identities}"))
    return {"id": identifier, "entryId": entry, "property": key, "candidates": candidates}


def find_conflicts(workspace, entries, registers):
    conflicts = []
    for id_, props in registers.items():
        if id_ not in entries:
            continue
        for key, register in props.items():
            if key.startswith("tag:"):
                continue
            candidates = choices(register)
            if len(candidates) < 2:
                continue
            conflict = _conflict(workspace, id_, key, candidates)
            if key == "content":
                path = PurePosixPath(entries[id_]["path"])
                stem = path.stem[:120]
                suffix = path.suffix[:24]
                conflict["copyPath"] = str(path.with_name(f"{stem}.conflict-{conflict['id']}{suffix}"))
            conflicts.append(conflict)
        deletion = props.get("deleted", [])
        if not deletion or not deletion[0][1]:
            continue
        delete_record = deletion[0][0]
        edited = {}
        for key, register in props.items():
            if key == "deleted":
                continue
            for record, _ in register:
                if record != delete_record and not (observes(delete_record, record) or observes(record, delete_record)):
                    edited[candidate_id(record)] = False
        if entries[id_]["directory"]:
            prefix = entries[id_]["path"] + "/"
            for child, row in entries.items():
                if row.get("deleted") or not row["path"].startswith(prefix):
                    continue
                for record, _ in registers[child]["path"]:
                    if not (observes(delete_record, record) or observes(record, delete_record)):
                        edited[candidate_id(record)] = False
        if edited:
            entries[id_]["deleted"] = False
            candidates = [{"id": candidate_id(delete_record), "value": True}]
            candidates.extend({"id": key, "value": value} for key, value in sorted(edited.items()))
            conflicts.append(_conflict(workspace, id_, "deleted", candidates))
    return sorted(conflicts, key=lambda value: value["id"])
