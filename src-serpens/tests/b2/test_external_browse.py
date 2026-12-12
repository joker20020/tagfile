from uuid import uuid4

import pytest

from tagfile.workspace.registry import WorkspaceRegistry


@pytest.fixture
def linked_directory(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "folder").mkdir()
    (outside / "folder" / "札记.txt").write_text("镜湖", encoding="utf-8")
    (outside / "separate.txt").write_text("另一份文件", encoding="utf-8")
    registry = WorkspaceRegistry(tmp_path / "device")
    store = registry.store(registry.open(root).id)
    row = store.links.add(outside, "", str(uuid4()))
    return store, row["id"], outside


def test_browse_and_link_child_without_cataloguing_the_external_tree(linked_directory):
    store, entry, outside = linked_directory
    page = store.links.browse(entry, "", offset=0, limit=1)
    assert [(item["path"], item["directory"]) for item in page["entries"]] == [("folder", True)]
    assert page["nextOffset"] == 1
    assert store.links.preview(entry, "folder/札记.txt") == "镜湖"
    [root_link] = store.list_entries("", 0, 10)["entries"]
    assert root_link["id"] == entry
    child = store.links.add_child(entry, "folder/札记.txt", "", str(uuid4()))
    assert child["id"] != entry
    assert store.links.target(child["id"]) == outside / "folder" / "札记.txt"
    assert str(outside) not in (store.root / child["path"]).read_text(encoding="utf-8")


def test_cannot_read_outside_or_reuse_binding_for_replaced_directory(linked_directory, tmp_path):
    store, entry, outside = linked_directory
    with pytest.raises(ValueError):
        store.links.browse(entry, "../workspace", offset=0, limit=10)
    with pytest.raises(ValueError):
        store.links.preview(entry, tmp_path.as_posix() + "/secret.txt")
    outside.rename(tmp_path / "original")
    outside.mkdir()
    (outside / "secret.txt").write_text("unapproved", encoding="utf-8")
    with pytest.raises((ValueError, OSError)):
        store.links.preview(entry, "secret.txt")


def test_browse_skips_junction_or_symbolic_link(linked_directory, tmp_path):
    store, entry, outside = linked_directory
    secret = tmp_path / "secret"
    secret.mkdir()
    (secret / "protected.txt").write_text("unapproved", encoding="utf-8")
    try:
        (outside / "redirect").symlink_to(secret, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"Directory symlinks unavailable: {exc}")
    result = store.links.browse(entry, "", offset=0, limit=10)
    assert "redirect" not in {item["name"] for item in result["entries"]}
    assert result["skipped"] == ["redirect"]
    with pytest.raises(ValueError):
        store.links.preview(entry, "redirect/protected.txt")
    plan = store.links.plan_migration(entry, "imported")
    assert plan["files"] == 2
    assert plan["skipped"] == ["redirect"]
    store.links.materialize(entry, "imported", str(uuid4()))
    assert not (store.root / "imported" / "redirect").exists()
    with pytest.raises(ValueError, match="跳过"):
        store.links.move_original(entry)
    assert outside.exists()


def test_original_is_moved_only_after_verification_and_can_be_restored(linked_directory):
    store, entry, outside = linked_directory
    store.links.materialize(entry, "imported", str(uuid4()))
    assert outside.is_dir()
    original_file = outside / "folder" / "札记.txt"
    original_file.write_text("new data", encoding="utf-8")
    with pytest.raises(ValueError, match="迁入版本"):
        store.links.move_original(entry)
    original_file.write_text("镜湖", encoding="utf-8")
    assert store.links.move_original(entry)["state"] == "retained"
    assert not outside.exists()
    assert (store.root / "imported" / "folder" / "札记.txt").read_text(encoding="utf-8") == "镜湖"
    assert store.links.restore_original(entry)["state"] == "available"
    assert original_file.read_text(encoding="utf-8") == "镜湖"
