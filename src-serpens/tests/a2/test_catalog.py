from uuid import uuid4

import pytest

from tagfile.workspace.registry import WorkspaceRegistry


def test_listing_pages_are_stable_and_workspace_scoped(tmp_path):
    first, second = tmp_path / "A", tmp_path / "B"
    first.mkdir()
    second.mkdir()
    for index in range(257):
        (first / f"{index:03}.txt").touch()
    (second / "000.txt").touch()
    registry = WorkspaceRegistry(tmp_path / "device")
    a = registry.store(registry.open(first).id)
    b = registry.store(registry.open(second).id)
    page_one = a.list_entries("", 0, 256)
    page_two = a.list_entries("", 256, 256)
    assert len(page_one["entries"]) == 256
    assert [entry["name"] for entry in page_two["entries"]] == ["256.txt"]
    assert len(b.list_entries("", 0, 256)["entries"]) == 1
    with pytest.raises(KeyError):
        b.tag(page_one["entries"][0]["id"], "旅程", str(uuid4()), 0)


def test_metadata_rebuild_and_idempotent_replay(tmp_path):
    folder = tmp_path / "A"
    folder.mkdir()
    (folder / "山景.jpg").write_bytes(b"image")
    registry = WorkspaceRegistry(tmp_path / "device")
    store = registry.store(registry.open(folder).id)
    item = store.list_entries("", 0, 10)["entries"][0]
    operation = str(uuid4())
    committed = store.tag(item["id"], "旅行", operation, item["revision"])
    assert store.tag(item["id"], "旅行", operation, item["revision"]) == committed
    store.field(item["id"], "备注", "山景", str(uuid4()), committed["revision"])
    store.index_path.unlink()
    [restored] = store.list_entries("", 0, 10, "旅行")["entries"]
    assert restored["id"] == item["id"]
    assert restored["tags"] == ["旅行"]
    assert restored["fields"] == {"备注": "山景"}
    assert len(list((folder / ".tagfile" / "history").glob("*/*.json"))) == 2


def test_listing_outside_space_is_rejected(tmp_path):
    folder = tmp_path / "A"
    folder.mkdir()
    registry = WorkspaceRegistry(tmp_path / "device")
    store = registry.store(registry.open(folder).id)
    with pytest.raises(ValueError):
        store.list_entries("..", 0, 10)
