from uuid import uuid4

import pytest

from tagfile.workspace.registry import WorkspaceRegistry


@pytest.fixture
def space(tmp_path):
    directory = tmp_path / "files"
    directory.mkdir()
    registry = WorkspaceRegistry(tmp_path / "device")
    return registry.store(registry.open(directory).id)


def test_move_and_restore_preserve_id_and_metadata(space):
    source = space.root / "one.txt"
    source.write_text("contents")
    [entry] = space.list_entries("", 0, 10)["entries"]
    space.tag(entry["id"], "one", str(uuid4()), 0)
    moved = space.files.move(entry["id"], "two.txt", str(uuid4()))
    assert moved["id"] == entry["id"]
    assert moved["tags"] == ["one"]
    removed = space.files.recycle(moved["id"], str(uuid4()))
    assert not (space.root / "two.txt").exists()
    restored = space.files.restore(removed["id"], str(uuid4()))
    assert restored["tags"] == ["one"]
    assert (space.root / "two.txt").read_text() == "contents"


def test_copy_keeps_metadata_but_gets_a_new_id(space):
    (space.root / "photo.jpg").touch()
    [entry] = space.list_entries("", 0, 10)["entries"]
    space.tag(entry["id"], "travel", str(uuid4()), 0)
    copied = space.files.copy(entry["id"], "copy.jpg", str(uuid4()))
    assert copied["id"] != entry["id"]
    assert copied["tags"] == ["travel"]


def test_purge_requires_recycling_and_keeps_the_sync_tombstone(space):
    from tagfile.catalog.compat import Sidecar

    source = space.root / "draft.txt"
    source.write_text("discard")
    Sidecar(source).write(["草稿"])
    [entry] = space.list_entries("", 0, 10)["entries"]
    id_ = entry["id"]
    with pytest.raises(ValueError, match="回收区"):
        space.files.purge(id_, str(uuid4()))
    assert source.read_text() == "discard"

    space.files.recycle(id_, str(uuid4()))
    recycled = space.root / ".tagfile" / "trash" / id_
    assert Sidecar(recycled).path.is_file()
    operation = str(uuid4())
    assert space.files.purge(id_, operation) == {"purged": True}
    assert space.files.purge(id_, operation) == {"purged": True}
    assert not recycled.exists()
    assert not Sidecar(recycled).path.exists()
    assert space.files.trash() == []
    assert space._metadata(space._internal)[id_]["deleted"]
    with pytest.raises(FileNotFoundError):
        space.files.restore(id_, str(uuid4()))


def test_interrupted_folder_purge_finishes_on_reopen(space, tmp_path, monkeypatch):
    from tagfile.workspace import files

    folder = space.root / "folder"
    folder.mkdir()
    (folder / "nested.txt").write_text("discard")
    [entry] = space.list_entries("", 0, 10)["entries"]
    space.files.recycle(entry["id"], str(uuid4()))
    operation = str(uuid4())

    def interrupt(*args, **kwargs):
        raise OSError("interrupted")

    with monkeypatch.context() as failure:
        failure.setattr(files.shutil, "rmtree", interrupt)
        with pytest.raises(OSError, match="interrupted"):
            space.files.purge(entry["id"], operation)
    assert (space._internal / "purge" / operation / "nested.txt").exists()
    reopened = WorkspaceRegistry(tmp_path / "device").store(space.workspace_id)
    assert reopened.files.trash() == []
    assert not (space._internal / "purge" / operation).exists()


def test_materialize_link_keeps_entry_identity_and_original(space, tmp_path):
    external = tmp_path / "outside"
    external.mkdir()
    (external / "photo.txt").write_text("memory")
    link = space.links.add(external, "", str(uuid4()))
    assert link["kind"] == "link"
    space.tag(link["id"], "travel", str(uuid4()), link["revision"])
    imported = space.links.materialize(link["id"], "imported", str(uuid4()))
    assert imported["id"] == link["id"]
    assert imported["tags"] == ["travel"]
    assert (space.root / "imported" / "photo.txt").read_text() == "memory"
    assert (external / "photo.txt").read_text() == "memory"
    assert not (space.root / link["path"]).exists()


def test_interrupted_verified_migration_is_recovered_on_reopen(tmp_path, monkeypatch):
    from tagfile.workspace import files

    root = tmp_path / "workspace"
    root.mkdir()
    external = tmp_path / "outside.txt"
    external.write_text("keep both", encoding="utf-8")
    registry = WorkspaceRegistry(tmp_path / "device")
    workspace = registry.open(root)
    store = registry.store(workspace.id)
    link = store.links.add(external, "", str(uuid4()))
    with monkeypatch.context() as interrupted:
        def stop(staging, destination, identity):
            raise OSError("interrupted before publish")

        interrupted.setattr(files, "publish_verified", stop)
        with pytest.raises(OSError, match="interrupted"):
            store.links.materialize(link["id"], "local.txt", str(uuid4()))
    assert external.read_text(encoding="utf-8") == "keep both"
    assert not (root / "local.txt").exists()
    reopened = WorkspaceRegistry(tmp_path / "device").store(workspace.id)
    [entry] = reopened.list_entries("", 0, 10)["entries"]
    assert (entry["id"], entry["path"]) == (link["id"], "local.txt")
    assert (root / "local.txt").read_text(encoding="utf-8") == "keep both"


def test_recycle_recovers_after_rename_before_journal_write(tmp_path, monkeypatch):
    from tagfile.workspace import files

    root = tmp_path / "space"
    root.mkdir()
    original = root / "draft.txt"
    original.write_text("recover", encoding="utf-8")
    registry = WorkspaceRegistry(tmp_path / "device")
    workspace = registry.open(root)
    store = registry.store(workspace.id)
    [entry] = store.list_entries("", 0, 10)["entries"]
    real_write = files.write_json

    def interrupt(path, data):
        if path.parent.name == "intents" and data["status"] == "moved":
            raise OSError("power loss")
        return real_write(path, data)

    with monkeypatch.context() as failure:
        failure.setattr(files, "write_json", interrupt)
        with pytest.raises(OSError, match="power loss"):
            store.files.recycle(entry["id"], str(uuid4()))
    assert not original.exists()
    recovered = WorkspaceRegistry(tmp_path / "device").store(workspace.id)
    assert [row["id"] for row in recovered.files.trash()] == [entry["id"]]
    recovered.files.restore(entry["id"], str(uuid4()))
    assert original.read_text(encoding="utf-8") == "recover"


def test_moving_and_copying_preserve_sidecar_and_unknown_fields(space):
    from tagfile.catalog.compat import Sidecar
    from tagfile.workspace.records import write_json

    source = space.root / "image.jpg"
    source.touch()
    space.catalog.configure("sidecar", " ", "")
    sidecar = Sidecar(source)
    write_json(sidecar.path, {"description": "原说明", "tags": [{"title": "旅行", "textcolor": "white"}]})
    [entry] = space.list_entries("", 0, 10)["entries"]
    space.files.move(entry["id"], "renamed.jpg", str(uuid4()))
    [renamed] = space.list_entries("", 0, 10)["entries"]
    assert renamed["tags"] == ["旅行"]
    assert renamed["description"] == "原说明"
    space.files.copy(renamed["id"], "copy.jpg", str(uuid4()))
    assert Sidecar(space.root / "copy.jpg").read()["tags"][0]["textcolor"] == "white"
    assert not sidecar.path.exists()


def test_resuming_copy_rejects_replaced_parent_link(space, tmp_path):
    from concurrent.futures import CancelledError

    (space.root / "src.txt").write_text("local content", encoding="utf-8")
    (space.root / "destination").mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    [entry] = space.list_entries("", 0, 10, "src.txt")["entries"]
    operation = str(uuid4())

    def cancel():
        raise CancelledError()

    with pytest.raises(CancelledError):
        space.files._move("copy", entry["id"], "destination/copied.txt", operation, progress=cancel)
    (space.root / "destination").rmdir()
    try:
        (space.root / "destination").symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"Directory symlinks unavailable: {exc}")
    with pytest.raises(ValueError):
        space.files.copy(entry["id"], "destination/copied.txt", operation)
    assert not (outside / "copied.txt").exists()
