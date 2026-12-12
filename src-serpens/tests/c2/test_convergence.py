from uuid import uuid4

from tagfile.sync.service import SyncService
from tagfile.workspace.registry import WorkspaceRegistry


def test_offline_metadata_content_changes_and_resolution_converge(tmp_path):
    a_registry = WorkspaceRegistry(tmp_path / "a")
    b_registry = WorkspaceRegistry(tmp_path / "b")
    a = SyncService(tmp_path / "a", a_registry.store)
    b = SyncService(tmp_path / "b", b_registry.store)
    source = tmp_path / "source"
    source.mkdir()
    workspace = a_registry.open(source).id
    (source / "note.txt").write_bytes(b"original")
    a_store = a_registry.store(workspace)
    original = a_store.list_entries("", 0, 256)["entries"][0]
    a_store.tag(original["id"], "old", str(uuid4()), original["revision"])
    a_id, b_id = a.identity(), b.identity()
    try:
        address = a.listen()
        b.pair(a_id["certificate"], a_id["deviceId"], **address)
        a.pair(b_id["certificate"], b_id["deviceId"], "127.0.0.1", 1)
        a.share(workspace, b_id["deviceId"])
        target = tmp_path / "target"
        target.mkdir()
        b.accept(workspace, a_id["deviceId"], target)
        b_registry.open(target)
        b.sync(workspace, a_id["deviceId"])
        b_store = b_registry.store(workspace)
        for store, tag, field, updated in (
            (a_store, "left", "first", b"left version"), (b_store, "right", "second", b"right version")
        ):
            row = store.list_entries("", 0, 256)["entries"][0]
            store.tag(row["id"], tag, str(uuid4()), row["revision"])
            row = store.list_entries("", 0, 256)["entries"][0]
            if tag == "right":
                store.tag(row["id"], "old", str(uuid4()), row["revision"], remove=True)
                row = store.list_entries("", 0, 256)["entries"][0]
            store.record({**row, "fields": {"status": tag, field: True}}, {"manual": field}, str(uuid4()), row)
            (store.root / "note.txt").write_bytes(updated)
        b.sync(workspace, a_id["deviceId"])
        for service in (a, b):
            row = next(row for row in service.status(workspace)["entries"] if row["path"] == "note.txt")
            assert set(row["tags"]) == {"left", "right"}
            assert row["fields"]["first"] and row["fields"]["second"]
        assert a.conflicts(workspace) == b.conflicts(workspace)
        conflicts = {row["property"]: row for row in b.conflicts(workspace)}
        assert {row["value"] for row in conflicts["field:status"]["candidates"]} == {"left", "right"}
        copy_path = conflicts["content"]["copyPath"]
        assert (source / "note.txt").read_bytes() == (target / "note.txt").read_bytes()
        assert (source / copy_path).read_bytes() == (target / copy_path).read_bytes()
        b.resolve(workspace, conflicts["field:status"]["id"], conflicts["field:status"]["candidates"][1]["id"])
        b.sync(workspace, a_id["deviceId"])
        assert all(row["property"] != "field:status" for row in a.conflicts(workspace))
    finally:
        a.stop()
        b.stop()


def test_parent_delete_preserves_concurrent_child_addition(tmp_path):
    a_registry = WorkspaceRegistry(tmp_path / "a")
    b_registry = WorkspaceRegistry(tmp_path / "b")
    a = SyncService(tmp_path / "a", a_registry.store)
    b = SyncService(tmp_path / "b", b_registry.store)
    source, target = tmp_path / "source", tmp_path / "target"
    source.mkdir()
    target.mkdir()
    workspace = a_registry.open(source).id
    (source / "folder").mkdir()
    a_store = a_registry.store(workspace)
    a_id, b_id = a.identity(), b.identity()
    try:
        b.pair(a_id["certificate"], a_id["deviceId"], **a.listen())
        a.pair(b_id["certificate"], b_id["deviceId"], "127.0.0.1", 1)
        a.share(workspace, b_id["deviceId"])
        b.accept(workspace, a_id["deviceId"], target)
        b_registry.open(target)
        b.sync(workspace, a_id["deviceId"])
        folder = a_store.list_entries("", 0, 256)["entries"][0]
        a_store.files.recycle(folder["id"], str(uuid4()))
        (target / "folder" / "created.txt").write_text("recover me", encoding="utf-8")
        b.sync(workspace, a_id["deviceId"])
        assert (source / "folder" / "created.txt").read_text(encoding="utf-8") == "recover me"
        assert a.conflicts(workspace) == b.conflicts(workspace)
        assert b.conflicts(workspace)[0]["property"] == "deleted"
        assert b.conflicts(workspace)[0]["entryId"] == folder["id"]
    finally:
        a.stop()
        b.stop()
