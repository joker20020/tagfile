import pytest

from tagfile.sync.service import SyncService
from tagfile.sync.transfer import BLOCK_SIZE
from tagfile.workspace.registry import WorkspaceRegistry


def test_transfer_resumes_with_only_missing_verified_chunks(tmp_path):
    a_registry = WorkspaceRegistry(tmp_path / "a")
    b_registry = WorkspaceRegistry(tmp_path / "b")
    a = SyncService(tmp_path / "a", a_registry.store)
    b = SyncService(tmp_path / "b", b_registry.store)
    source = tmp_path / "source"
    source.mkdir()
    workspace = a_registry.open(source).id
    chunks = [byte * BLOCK_SIZE for byte in (b"a", b"b", b"c", b"d")]
    (source / "four.bin").write_bytes(b"".join(chunks))
    a_id, b_id = a.identity(), b.identity()
    try:
        b.pair(a_id["certificate"], a_id["deviceId"], **a.listen())
        a.pair(b_id["certificate"], b_id["deviceId"], "127.0.0.1", 1)
        a.share(workspace, b_id["deviceId"])
        target = tmp_path / "target"
        target.mkdir()
        b.accept(workspace, a_id["deviceId"], target)
        b_registry.open(target)
        assert b.sync(workspace, a_id["deviceId"])["receivedBytes"] == 4 * BLOCK_SIZE
        chunks[1] = b"e" * BLOCK_SIZE
        (source / "four.bin").write_bytes(b"".join(chunks))
        assert b.sync(workspace, a_id["deviceId"])["receivedBytes"] == BLOCK_SIZE
        chunks[1:3] = [b"f" * BLOCK_SIZE, b"g" * BLOCK_SIZE]
        (source / "four.bin").write_bytes(b"".join(chunks))
        chunk_folder = tmp_path / "b" / "sync" / "spaces" / workspace / "blocks"
        initial = len(list(chunk_folder.iterdir()))

        def interrupt():
            if len(list(chunk_folder.iterdir())) > initial:
                raise ConnectionAbortedError("simulated transfer interruption")

        with pytest.raises(ConnectionAbortedError):
            b.sync(workspace, a_id["deviceId"], progress=interrupt)
        assert (target / "four.bin").read_bytes() != b"".join(chunks)
        b = SyncService(tmp_path / "b", b_registry.store)
        assert b.sync(workspace, a_id["deviceId"])["receivedBytes"] == BLOCK_SIZE
        assert (target / "four.bin").read_bytes() == b"".join(chunks)
    finally:
        a.stop()
        b.stop()
