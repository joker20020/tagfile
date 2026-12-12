from uuid import uuid4

import pytest

from tagfile.workspace.records import write_json
from tagfile.workspace.registry import WorkspaceRegistry


def workspace(tmp_path, name="library"):
    root = tmp_path / name
    root.mkdir()
    registry = WorkspaceRegistry(tmp_path / "device")
    return registry.store(registry.open(root).id)


def add_entry(store, path, field, value):
    file = store.root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.touch()
    row = store.observe(file)
    return store.field(row["id"], field, value, str(uuid4()), row["revision"])


def portable_files(store):
    return {path.relative_to(store.root): path.read_bytes()
            for path in store._internal.rglob("*") if path.is_file()}


def test_preview_is_read_only_and_confirmation_keeps_unconvertible_values(tmp_path):
    store = workspace(tmp_path)
    old = store.catalog.define_field({"name": "Rating", "type": "text"})
    numeric = add_entry(store, "nested/number.txt", "Rating", "12.5")
    failed = add_entry(store, "old.txt", "Rating", "unknown")
    (store.root / "missing-value.txt").touch()
    new = {**old, "name": "Score", "type": "number"}

    original = portable_files(store)
    preview = store.catalog.preview_field_change(store, new)
    assert (preview["total"], preview["converted"], preview["failed"]) == (2, 1, 1)
    rows = {row["entryId"]: row for row in preview["entries"]}
    assert rows[numeric["id"]]["path"] == "nested/number.txt"
    assert rows[numeric["id"]]["newValue"] == 12.5
    assert rows[failed["id"]]["oldValue"] == "unknown"
    assert portable_files(store) == original

    confirmed = store.catalog.confirm_field_change(store, new, preview["token"])
    assert confirmed["id"] == old["id"]
    entries = {row["path"]: row for row in store.list_entries("", 0, 10, recursive=True)["entries"]}
    assert entries["nested/number.txt"]["fields"] == {"Score": 12.5}
    assert entries["nested/number.txt"]["revision"] == numeric["revision"] + 1
    assert entries["old.txt"]["fields"] == {"Score": "unknown"}
    assert entries["old.txt"]["revision"] == failed["revision"]
    assert entries["missing-value.txt"]["fields"] == {}
    assert store.catalog.preview_field_change(store, confirmed)["failed"] == 1


def test_stale_preview_cannot_overwrite_a_new_edit(tmp_path):
    store = workspace(tmp_path)
    old = store.catalog.define_field({"name": "Rating", "type": "text"})
    row = add_entry(store, "file.txt", "Rating", "12")
    new = {**old, "type": "number"}
    preview = store.catalog.preview_field_change(store, new)
    store.field(row["id"], "Rating", "34", str(uuid4()), row["revision"])
    original = portable_files(store)

    with pytest.raises(ValueError, match="重新预览"):
        store.catalog.confirm_field_change(store, new, preview["token"])
    assert portable_files(store) == original


def test_preview_cannot_cross_workspaces_with_identical_field_definitions(tmp_path):
    store = workspace(tmp_path)
    old = store.catalog.define_field({"name": "Rating", "type": "text"})
    new = {**old, "type": "number"}
    preview = store.catalog.preview_field_change(store, new)
    other = workspace(tmp_path, "other")
    write_json(other.catalog.path, store.catalog.read())

    with pytest.raises(ValueError, match="重新预览"):
        other.catalog.confirm_field_change(other, new, preview["token"])
    assert other.catalog.read()["fields"] == [old]


def test_old_field_name_still_uses_the_migrated_type_when_editing(tmp_path):
    store = workspace(tmp_path)
    old = store.catalog.define_field({"name": "Rating", "type": "text"})
    new = {**old, "name": "Score", "type": "number"}
    preview = store.catalog.preview_field_change(store, new)
    store.catalog.confirm_field_change(store, new, preview["token"])
    (store.root / "file.txt").touch()
    [entry] = store.list_entries("", 0, 10)["entries"]

    with pytest.raises(ValueError):
        store.field(entry["id"], "Rating", "text", str(uuid4()), 0)
    updated = store.field(entry["id"], "Rating", 7, str(uuid4()), 0)
    assert updated["fields"] == {"Score": 7}


def test_enum_option_removal_requires_confirmation_and_leaves_old_option_visible(tmp_path):
    store = workspace(tmp_path)
    old = store.catalog.define_field({"name": "Status", "type": "enum", "options": ["Open", "Closed"]})
    add_entry(store, "open.txt", "Status", "Open")
    add_entry(store, "closed.txt", "Status", "Closed")
    new = {**old, "options": ["Open"]}

    with pytest.raises(ValueError, match="预览"):
        store.catalog.define_field(new)
    preview = store.catalog.preview_field_change(store, new)
    assert (preview["converted"], preview["unchanged"], preview["failed"]) == (0, 1, 1)
    store.catalog.confirm_field_change(store, new, preview["token"])
    entries = {row["path"]: row for row in store.list_entries("", 0, 10)["entries"]}
    assert entries["closed.txt"]["fields"] == {"Status": "Closed"}
    with pytest.raises(ValueError):
        store.field(entries["open.txt"]["id"], "Status", "Closed", str(uuid4()), 1)


def test_number_conversion_reports_precision_loss_without_replacing_the_original(tmp_path):
    store = workspace(tmp_path)
    old = store.catalog.define_field({"name": "Number", "type": "text"})
    add_entry(store, "safe.txt", "Number", "0.125")
    add_entry(store, "rounded.txt", "Number", "0.1234567890123456789")
    add_entry(store, "large.txt", "Number", "9007199254740993")
    add_entry(store, "infinity.txt", "Number", "Infinity")

    preview = store.catalog.preview_field_change(store, {**old, "type": "number"})
    rows = {row["path"]: row for row in preview["entries"]}
    assert rows["safe.txt"]["newValue"] == 0.125
    assert {row["path"] for row in rows.values() if row["status"] == "failed"} == {
        "rounded.txt", "large.txt", "infinity.txt",
    }


def test_interrupted_migration_can_be_reviewed_again_without_repeating_writes(tmp_path, monkeypatch):
    store = workspace(tmp_path)
    old = store.catalog.define_field({"name": "Rating", "type": "text"})
    add_entry(store, "a.txt", "Rating", "12")
    add_entry(store, "b.txt", "Rating", "34")
    new = {**old, "type": "number"}
    preview = store.catalog.preview_field_change(store, new)
    record = store.record

    def fail_on_second(entry, *args, **kwargs):
        if entry["path"] == "b.txt":
            raise OSError("interrupted write")
        return record(entry, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(store, "record", fail_on_second)
        with pytest.raises(OSError, match="interrupted write"):
            store.catalog.confirm_field_change(store, new, preview["token"])

    assert store.catalog.read()["fields"] == [old]
    with pytest.raises(ValueError, match="重新预览"):
        store.catalog.confirm_field_change(store, new, preview["token"])
    updated = store.catalog.preview_field_change(store, new)
    assert (updated["converted"], updated["unchanged"]) == (1, 1)
    store.catalog.confirm_field_change(store, new, updated["token"])
    entries = {row["path"]: row for row in store.list_entries("", 0, 10)["entries"]}
    assert entries["a.txt"]["fields"] == {"Rating": 12}
    assert entries["b.txt"]["fields"] == {"Rating": 34}
    assert entries["a.txt"]["revision"] == entries["b.txt"]["revision"] == 2
