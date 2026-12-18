from uuid import uuid4

import pytest

from tagfile.sync.protocol import call, connect
from tagfile.sync import service as networking
from tagfile.sync.membership import writer_state
from tagfile.sync.service import SyncService
from tagfile.workspace.records import read_json
from tagfile.workspace.registry import WorkspaceRegistry


def devices(tmp_path, count=2, retention=0):
    registries = [WorkspaceRegistry(tmp_path / f"device-{i}") for i in range(count)]
    services = [SyncService(tmp_path / f"device-{i}", registry.store, tombstone_retention=retention)
                for i, registry in enumerate(registries)]
    roots = [tmp_path / f"root-{i}" for i in range(count)]
    for root in roots:
        root.mkdir()
    owner = services[0]
    owner_id = owner.identity()
    address = owner.listen()
    workspace = registries[0].open(roots[0]).id
    for index in range(1, count):
        member, root, registry = services[index], roots[index], registries[index]
        member_id = member.identity()
        member.pair(owner_id["certificate"], owner_id["deviceId"], **address)
        owner.pair(member_id["certificate"], member_id["deviceId"], "127.0.0.1", 1)
        owner.share(workspace, member_id["deviceId"])
        member.accept(workspace, owner_id["deviceId"], root)
        registry.open(root)
    return registries, services, roots, workspace


def test_reenrolled_device_bootstraps_without_uploading_offline_files(tmp_path):
    registries, (a, b), (source, stale), workspace = devices(tmp_path)
    owner, member = a.identity()["deviceId"], b.identity()["deviceId"]
    try:
        (source / "retired.txt").write_text("old", encoding="utf-8")
        (source / "live.txt").write_text("keep", encoding="utf-8")
        b.sync(workspace, owner)
        stale_store = registries[1].store(workspace)
        stale_entry = next(row for row in stale_store.list_entries("", 0, 20)["entries"] if row["path"] == "retired.txt")
        stale_store.tag(stale_entry["id"], "not admitted", str(uuid4()), stale_entry["revision"])
        with stale_store._lock:
            stale_replica = b._replica(workspace, stale_store)
            stale_replica.capture()
            stale_change = stale_replica.journal.envelopes[-1]
        a.revoke(workspace, member)
        (stale / "retired.txt").write_text("offline changes", encoding="utf-8")
        a_store = registries[0].store(workspace)
        entry = next(row for row in a_store.list_entries("", 0, 20)["entries"] if row["path"] == "retired.txt")
        a_store.files.recycle(entry["id"], str(uuid4()))
        a.share(workspace, member)
        with connect(b.device, b._peer(owner)) as stream, pytest.raises(PermissionError):
            call(stream, "offer", workspaceId=workspace, envelope=stale_change)
        unauthorized_writer = writer_state(a._membership(workspace)["value"])["actors"][member]
        early_write = {**stale_change["value"], "actor": unauthorized_writer, "sequence": 1,
                       "operationId": str(uuid4()), "seen": {}}
        with connect(b.device, b._peer(owner)) as stream, pytest.raises(PermissionError):
            call(stream, "offer", workspaceId=workspace,
                 envelope={"value": early_write, "signature": b.device.sign(early_write)})
        with pytest.raises((PermissionError, ValueError)):
            b.sync(workspace, owner)
        with pytest.raises(ValueError):
            b.accept(workspace, owner, stale)
        fresh = tmp_path / "fresh"
        fresh.mkdir()
        assert b.accept(workspace, owner, fresh)["rejoin"] is True
        registries[1].forget(workspace)
        registries[1].open(fresh)
        calls = 0

        def interrupt():
            nonlocal calls
            calls += 1
            if calls == 2:
                raise InterruptedError("interrupted during checkpoint")

        with pytest.raises(InterruptedError):
            b.sync(workspace, owner, progress=interrupt)
        assert [path.name for path in fresh.iterdir()] == [".tagfile"]
        registries[1].store(workspace).search.reconcile()
        assert b.sync(workspace, owner)["bootstrapped"] is True
        assert (stale / "retired.txt").read_text(encoding="utf-8") == "offline changes"
        assert (fresh / "live.txt").read_text(encoding="utf-8") == "keep"
        assert not (fresh / "retired.txt").exists()
        assert not (source / "retired.txt").exists()
        with connect(b.device, b._peer(owner)) as stream, pytest.raises(PermissionError):
            call(stream, "offer", workspaceId=workspace, envelope=stale_change)
        b.lookup_store = lambda _: stale_store
        try:
            with pytest.raises(PermissionError, match="新目录"):
                b.sync(workspace, owner)
        finally:
            b.lookup_store = registries[1].store
        (fresh / "new.txt").write_text("legitimate", encoding="utf-8")
        b.sync(workspace, owner)
        assert (source / "new.txt").read_text(encoding="utf-8") == "legitimate"
    finally:
        a.stop()
        b.stop()


def test_tombstone_waits_for_every_active_member_then_compacts(tmp_path):
    registries, (a, b, c), (source, b_root, c_root), workspace = devices(tmp_path, count=3)
    owner = a.identity()["deviceId"]
    try:
        (source / "obsolete.txt").write_bytes(b"old version")
        b.sync(workspace, owner)
        c.sync(workspace, owner)
        store = registries[0].store(workspace)
        initial = store.list_entries("", 0, 20)["entries"][0]
        store.files.recycle(initial["id"], str(uuid4()))
        b.sync(workspace, owner)
        assert a.status(workspace)["tombstones"] == {"pending": 1, "collected": 0}
        assert (source / ".tagfile" / "trash" / initial["id"]).exists()
        c.sync(workspace, owner)
        assert a.status(workspace)["tombstones"] == {"pending": 0, "collected": 1}
        assert not (source / ".tagfile" / "trash" / initial["id"]).exists()
        journal = read_json(tmp_path / "device-0" / "sync" / "spaces" / workspace / "journal.json")
        old_history = [change for change in journal["changes"] if change["value"]["entryId"] == initial["id"]]
        assert len(old_history) >= 2
        assert all("changes" not in change["value"] for change in old_history)
        assert not (source / ".tagfile" / "entries" / f"{initial['id']}.json").exists()
        b.sync(workspace, owner)
        assert not (b_root / ".tagfile" / "trash" / initial["id"]).exists()
        assert not (c_root / "obsolete.txt").exists()
        (source / "obsolete.txt").write_bytes(b"new intentional addition")
        b.sync(workspace, owner)
        live = a.status(workspace)["entries"][0]
        assert live["id"] != initial["id"]
        assert (b_root / "obsolete.txt").read_bytes() == b"new intentional addition"
    finally:
        for service in (a, b, c):
            service.stop()


def test_member_confirmation_does_not_bypass_retention_period(tmp_path, monkeypatch):
    clock = [10000]
    monkeypatch.setattr(networking, "time", lambda: clock[0])
    registries, (a, b), (source, _), workspace = devices(tmp_path, retention=60)
    owner = a.identity()["deviceId"]
    try:
        (source / "gone.txt").write_text("old", encoding="utf-8")
        b.sync(workspace, owner)
        store = registries[0].store(workspace)
        entry = store.list_entries("", 0, 20)["entries"][0]
        store.files.recycle(entry["id"], str(uuid4()))
        b.sync(workspace, owner)
        clock[0] += 59
        b.sync(workspace, owner)
        assert a.status(workspace)["tombstones"] == {"pending": 1, "collected": 0}
        clock[0] += 1
        b.sync(workspace, owner)
        assert b.status(workspace)["tombstones"] == {"pending": 0, "collected": 1}
    finally:
        a.stop()
        b.stop()
