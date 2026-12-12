import hashlib

import pytest

from tagfile.sync.transfer import BLOCK_SIZE, BlockStore


def test_verified_blocks_survive_restart_and_reuse_across_manifests(tmp_path):
    source = tmp_path / "source"
    blocks = [byte * (1024 * 1024) for byte in (b"a", b"b", b"c", b"d")]
    source.write_bytes(b"".join(blocks))
    sender = BlockStore(tmp_path / "sender")
    receiver_path = tmp_path / "receiver"
    receiver = BlockStore(receiver_path)
    manifest = sender.scan(source)
    assert BLOCK_SIZE == 1024 * 1024
    hashes = manifest["blocks"]
    receiver.put(hashes[0], sender.get(hashes[0]))
    with pytest.raises(ValueError):
        receiver.put(hashes[1], b"corrupt")
    receiver = BlockStore(receiver_path)
    assert receiver.missing(manifest) == hashes[1:]
    for digest in receiver.missing(manifest):
        receiver.put(digest, sender.get(digest))
    target = tmp_path / "target"
    receiver.install(manifest, target)
    assert hashlib.sha256(target.read_bytes()).hexdigest() == manifest["sha256"]
    blocks[1] = b"e" * BLOCK_SIZE
    source.write_bytes(b"".join(blocks))
    changed = sender.scan(source)
    assert receiver.missing(changed) == [changed["blocks"][1]]


@pytest.mark.parametrize("data", [b"", b"short", b"x" * (2 * 1024 * 1024) + b"tail"])
def test_empty_and_short_files_and_repeated_chunks(tmp_path, data):
    source = tmp_path / "source"
    source.write_bytes(data)
    sender = BlockStore(tmp_path / "sender")
    receiver = BlockStore(tmp_path / "receiver")
    manifest = sender.scan(source)
    missing = receiver.missing(manifest)
    assert len(missing) == len(set(manifest["blocks"]))
    for digest in missing:
        receiver.put(digest, sender.get(digest))
    target = tmp_path / "target"
    receiver.install(manifest, target)
    assert target.read_bytes() == data
