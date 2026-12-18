from contextlib import closing
from uuid import uuid4

from tagfile.sync.service import SyncService
from tagfile.workspace.records import write_json
from tagfile.workspace.registry import WorkspaceRegistry


def test_first_sync_keeps_links_and_excluded_files_metadata_only(tmp_path, monkeypatch):
    a_registry = WorkspaceRegistry(tmp_path / "a")
    b_registry = WorkspaceRegistry(tmp_path / "b")
    a = SyncService(tmp_path / "a", a_registry.store)
    b = SyncService(tmp_path / "b", b_registry.store)
    root = tmp_path / "source"
    root.mkdir()
    workspace = a_registry.open(root).id
    (root / "main.txt").write_bytes(b"content")
    (root / "duplicate.txt").write_bytes(b"content")
    (root / "excluded").mkdir()
    (root / "excluded" / "paper.txt").write_bytes(b"paper")
    write_json(root / "excluded" / ".ts" / "paper.txt.json", {"description": "research notes"})
    (root / "excluded" / "include").mkdir()
    (root / "excluded" / "include" / "selected.txt").write_bytes(b"selected")
    external = tmp_path / "external"
    external.mkdir()
    (external / "private.txt").write_bytes(b"do not send")
    store = a_registry.store(workspace)
    store.links.add(external, "", str(uuid4()))
    store.catalog.groups([{"title": "Topics", "children": [{"title": "Writing"}]}])
    store.catalog.define_field({"name": "reviewed", "type": "bool"})
    a_id, b_id = a.identity(), b.identity()
    a_address = a.listen()
    try:
        b.pair(a_id["certificate"], a_id["deviceId"], **a_address)
        a.pair(b_id["certificate"], b_id["deviceId"], "127.0.0.1", 1)
        a.share(workspace, b_id["deviceId"])
        destination = tmp_path / "destination"
        destination.mkdir()
        b.accept(workspace, a_id["deviceId"], destination)
        assert b_registry.open(destination).id == workspace
        b.set_policy(workspace, "excluded", False)
        b.set_policy(workspace, "excluded/include", True)
        receiver = b_registry.store(workspace)
        notifications = []
        receiver.search.notify = lambda: notifications.append(True)

        def no_scan(*args, **kwargs):
            raise AssertionError("receiver should use the signed index records")

        monkeypatch.setattr(receiver, "_walk", no_scan)
        result = b.sync(workspace, a_id["deviceId"])
        assert result["receivedBytes"] == len(b"contentselected")
        files = {row["path"]: row for row in b.status(workspace)["entries"]}
        assert files["main.txt"]["id"] != files["duplicate.txt"]["id"]
        assert files["excluded/paper.txt"]["contentState"] == "notDownloaded"
        assert receiver.search.complete()
        receiver.search.reconcile()
        with closing(receiver.search.connect()) as db:
            assert db.execute("SELECT count(*) FROM search_files").fetchone()[0] == len(files)
            assert db.execute("SELECT extra FROM search_files WHERE path='excluded/paper.txt'").fetchone()[0] == "research notes"
        pending = [files["excluded/paper.txt"]]
        assert receiver.list_entries("", 0, 1, "type:txt", virtual=pending)["total"] == 4
        assert receiver.list_entries("", 0, 1, "research", virtual=pending)["entries"] == pending
        assert receiver.list_entries("", 0, 1, "selected.txt")["total"] == 1
        assert "private.txt" not in repr(files)
        assert str(external) not in (destination / "external.taglink").read_text()
        assert not (destination / "excluded/paper.txt").exists()
        assert (destination / "excluded/include/selected.txt").read_bytes() == b"selected"
        assert (destination / "duplicate.txt").read_bytes() == b"content"
        remote_catalog = b_registry.store(workspace).catalog.read()
        assert remote_catalog["groups"][0]["children"][0]["title"] == "Writing"
        assert remote_catalog["fields"][0]["name"] == "reviewed"
        assert b.sync(workspace, a_id["deviceId"], entry_id=files["excluded/paper.txt"]["id"])["receivedBytes"] == len(b"paper")
        assert (destination / "excluded/paper.txt").read_bytes() == b"paper"
        assert receiver.list_entries("", 0, 10, "research")["total"] == 1
        row = store.list_entries("", 0, 10, "main.txt")["entries"][0]
        tag = store.tag(row["id"], "virtual machine", str(uuid4()), row["revision"])
        store.field(tag["id"], "status", "active", str(uuid4()), tag["revision"])
        notifications.clear()
        b.sync(workspace, a_id["deviceId"])
        assert notifications == [True]
        assert receiver.list_entries("", 0, 10, '+"virtual machine" status:active')["total"] == 1
        store.files.move(tag["id"], "changed.txt", str(uuid4()))
        b.sync(workspace, a_id["deviceId"])
        assert receiver.list_entries("", 0, 10, "changed.txt")["total"] == 1
        assert receiver.list_entries("", 0, 10, "main.txt")["total"] == 0
        store.files.recycle(tag["id"], str(uuid4()))
        b.sync(workspace, a_id["deviceId"])
        assert receiver.list_entries("", 0, 10, "changed.txt")["total"] == 0
    finally:
        a.stop()
        b.stop()


def test_workspace_ancestor_does_not_publish_device_private_files(tmp_path):
    source, target = tmp_path / "source", tmp_path / "target"
    source.mkdir()
    target.mkdir()
    a_device = source / "app-state"
    a_registry = WorkspaceRegistry(a_device)
    b_registry = WorkspaceRegistry(tmp_path / "b")
    a = SyncService(a_device, a_registry.store)
    b = SyncService(tmp_path / "b", b_registry.store)
    workspace = a_registry.open(source).id
    (source / "ordinary.txt").write_text("portable", encoding="utf-8")
    a_id, b_id = a.identity(), b.identity()
    try:
        b.pair(a_id["certificate"], a_id["deviceId"], **a.listen())
        a.pair(b_id["certificate"], b_id["deviceId"], "127.0.0.1", 1)
        a.share(workspace, b_id["deviceId"])
        b.accept(workspace, a_id["deviceId"], target)
        b_registry.open(target)
        b.sync(workspace, a_id["deviceId"])
        assert [entry["path"] for entry in b.status(workspace)["entries"]] == ["ordinary.txt"]
        assert not (target / "app-state").exists()
    finally:
        a.stop()
        b.stop()
