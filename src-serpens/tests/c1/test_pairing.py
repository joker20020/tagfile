import pytest

from tagfile.sync.service import SyncService
from tagfile.workspace.registry import WorkspaceRegistry


def test_mutual_pairing_shares_only_granted_space(tmp_path):
    left_registry = WorkspaceRegistry(tmp_path / "left")
    right_registry = WorkspaceRegistry(tmp_path / "right")
    left = SyncService(tmp_path / "left", left_registry.store)
    right = SyncService(tmp_path / "right", right_registry.store)
    left_path = tmp_path / "left-a"
    left_path.mkdir()
    shared = left_registry.open(left_path).id
    hidden_path = tmp_path / "left-b"
    hidden_path.mkdir()
    hidden = left_registry.open(hidden_path).id
    a = left.identity()
    b = right.identity()
    assert a["deviceId"] != b["deviceId"]
    address = left.listen()
    try:
        with pytest.raises(ValueError):
            right.pair(a["certificate"], b["deviceId"], **address)
        right.pair(a["certificate"], a["deviceId"], **address)
        with pytest.raises((OSError, ValueError)):
            right.spaces(a["deviceId"])
        left.pair(b["certificate"], b["deviceId"], "127.0.0.1", 1)
        left.share(shared, b["deviceId"])
        assert right.spaces(a["deviceId"]) == [shared]
        with pytest.raises((PermissionError, ValueError)):
            right.accept(hidden, a["deviceId"], tmp_path / "hidden")
        assert not (tmp_path / "hidden").exists()
        left.revoke(shared, b["deviceId"])
        assert right.spaces(a["deviceId"]) == []
        left.unpair(b["deviceId"])
        with pytest.raises((OSError, ValueError)):
            right.spaces(a["deviceId"])
        assert left_registry.store(shared).list_entries("", 0, 256)["entries"] == []
    finally:
        left.stop()
        right.stop()


def test_discovery_returns_address_without_pairing(tmp_path):
    left = SyncService(tmp_path / "left", WorkspaceRegistry(tmp_path / "left").store)
    right = SyncService(tmp_path / "right", WorkspaceRegistry(tmp_path / "right").store)
    try:
        address = left.listen()
        discovery_port = left.announce(0)
        found = right.discover(timeout=0.2, host="127.0.0.1", port=discovery_port)
        assert found == [{"deviceId": left.identity()["deviceId"], **address}]
        assert right.peers() == []
        with pytest.raises(PermissionError):
            right.spaces(found[0]["deviceId"])
    finally:
        left.stop()
        right.stop()
