from hashlib import sha256

import pytest

from tagfile.sync.service import SyncService
from tagfile.workspace.registry import WorkspaceRegistry


def test_eviction_requires_a_verified_retained_copy_and_survives_restart(tmp_path):
    registries = [WorkspaceRegistry(tmp_path / f"device-{i}") for i in range(2)]
    a, b = [SyncService(tmp_path / f"device-{i}", registry.store) for i, registry in enumerate(registries)]
    a_id, b_id = a.identity(), b.identity()
    roots = [tmp_path / f"root-{i}" for i in range(2)]
    for root in roots:
        root.mkdir()
    workspace = registries[0].open(roots[0]).id
    payload = b"verified and retained"
    paths = [root / "keep.txt" for root in roots]
    paths[0].write_bytes(payload)
    entry = registries[0].store(workspace).list_entries("", 0, 256)["entries"][0]["id"]
    try:
        a.pair(b_id["certificate"], b_id["deviceId"], **b.listen())
        b.pair(a_id["certificate"], a_id["deviceId"], **a.listen())
        a.share(workspace, b_id["deviceId"])
        b.accept(workspace, a_id["deviceId"], roots[1])
        registries[1].open(roots[1])
        with pytest.raises((ValueError, OSError)):
            a.evict(workspace, entry, b_id["deviceId"])
        assert paths[0].read_bytes() == payload
        b.sync(workspace, a_id["deviceId"])
        assert a.evict(workspace, entry, b_id["deviceId"])["evicted"] is True
        assert not paths[0].exists()
        assert a.evict(workspace, entry, b_id["deviceId"])["holder"] == b_id["deviceId"]
        assert paths[1].read_bytes() == payload
        digest = sha256(payload).hexdigest()
        assert not (tmp_path / "device-0" / "sync" / "spaces" / workspace / "blocks" / digest).exists()
        a.stop()
        b.stop()
        a, b = [SyncService(tmp_path / f"device-{i}", registry.store) for i, registry in enumerate(registries)]
        a.pair(b_id["certificate"], b_id["deviceId"], **b.listen())
        b.pair(a_id["certificate"], a_id["deviceId"], **a.listen())
        assert a.status(workspace)["entries"][0]["evicted"] is True
        with pytest.raises((ValueError, OSError)):
            b.evict(workspace, entry, a_id["deviceId"])
        a.sync(workspace, b_id["deviceId"])
        assert not paths[0].exists()
        assert b.status(workspace)["entries"][0]["path"] == "keep.txt"
        assert a.sync(workspace, b_id["deviceId"], entry_id=entry)["receivedBytes"] == len(payload)
        assert paths[0].read_bytes() == payload
        assert a.status(workspace)["entries"][0]["contentState"] == "available"
        assert b.evict(workspace, entry, a_id["deviceId"])["evicted"] is True
        assert not paths[1].exists()
        assert paths[0].read_bytes() == payload
    finally:
        a.stop()
        b.stop()
