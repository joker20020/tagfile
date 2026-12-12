from uuid import uuid4

import pytest

from tagfile.sync.service import SyncService
from tagfile.workspace.registry import WorkspaceRegistry


def test_owner_revocation_blocks_a_member_but_preserves_relayed_signed_history(tmp_path):
    registries = [WorkspaceRegistry(tmp_path / f"device-{i}") for i in range(3)]
    services = [SyncService(tmp_path / f"device-{i}", registry.store) for i, registry in enumerate(registries)]
    a, b, c = services
    ids = [service.identity() for service in services]
    a_id, b_id, c_id = [identity["deviceId"] for identity in ids]
    roots = [tmp_path / f"root-{i}" for i in range(3)]
    for root in roots:
        root.mkdir()
    workspace = registries[0].open(roots[0]).id
    (roots[0] / "note.txt").write_text("original", encoding="utf-8")
    try:
        a_address = a.listen()
        for member, identity in ((b, ids[1]), (c, ids[2])):
            member.pair(ids[0]["certificate"], a_id, **a_address)
            a.pair(identity["certificate"], identity["deviceId"], "127.0.0.1", 1)
            a.share(workspace, identity["deviceId"])
        b.accept(workspace, a_id, roots[1])
        registries[1].open(roots[1])
        b.sync(workspace, a_id)
        b_store = registries[1].store(workspace)
        row = b_store.list_entries("", 0, 256)["entries"][0]
        b_store.tag(row["id"], "from-b", str(uuid4()), row["revision"])
        b.sync(workspace, a_id)
        known = a.status(workspace)["confirmations"]
        assert known[b_id]["value"]["frontier"][b_id] > 0
        assert c_id not in known
        a.revoke(workspace, b_id)
        with pytest.raises(PermissionError):
            b.sync(workspace, a_id)
        c.accept(workspace, a_id, roots[2])
        registries[2].open(roots[2])
        c.sync(workspace, a_id)
        assert c.status(workspace)["entries"][0]["tags"] == ["from-b"]
        assert set(a.status(workspace)["confirmations"]) == {c_id}
        assert a.status(workspace)["confirmations"][c_id]["value"]["frontier"][b_id] > 0
    finally:
        for service in services:
            service.stop()
