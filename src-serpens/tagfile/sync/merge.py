from pathlib import PurePosixPath

from .identity import canonical


def observes(record, other):
    return record["seen"].get(other["actor"], 0) >= other["sequence"]


def candidate_id(record):
    return f"{record['actor']}/{record['sequence']}"


def latest(register, record, value):
    if any(observes(current, record) for current, _ in register):
        return register
    concurrent = [pair for pair in register if not observes(record, pair[0])]
    return sorted([*concurrent, (record, value)], key=lambda pair: candidate_id(pair[0]))


def choices(register):
    distinct = {}
    for record, value in register:
        distinct.setdefault(canonical(value), {"id": candidate_id(record), "value": value})
    return list(distinct.values())


def merged_entries(records):
    entries = {}
    for record in records:
        entry = entries.setdefault(record["entryId"], {})
        for key, value in record["changes"].items():
            entry[key] = latest(entry.get(key, []), record, value)
    return entries


def row_from_registers(entry_id, registers):
    standard = {key: register[0][1] for key, register in registers.items()
                if not key.startswith(("field:", "tag:"))}
    return {
        **standard, "id": entry_id, "revision": 0,
        "name": PurePosixPath(standard["path"]).name if "path" in standard else "",
        "tags": sorted(key[4:] for key, register in registers.items()
                       if key.startswith("tag:") and any(value for _, value in register)),
        "fields": {key[6:]: register[0][1][1] for key, register in registers.items()
                   if key.startswith("field:") and register[0][1][0]},
    }
