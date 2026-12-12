from pathlib import Path
import shutil

import pytest

from serpens.runtime import CommandContext
from tagfile.app import create_app
from tagfile.workspace.registry import WorkspaceRegistry


def test_drive_slot_replacement_is_offline_and_cannot_use_a_cached_store(tmp_path):
    before = tmp_path / "old-mount"
    mounted = tmp_path / "changed-mount"
    before.mkdir()
    registry = WorkspaceRegistry(tmp_path / "device")
    workspace = registry.open(before)
    store = registry.store(workspace.id)
    before.rename(mounted)
    before.mkdir()
    shutil.copytree(mounted / ".tagfile", before / ".tagfile")
    (before / "other.txt").write_text("wrong drive", encoding="utf-8")
    assert not registry.get(workspace.id).available
    with pytest.raises((OSError, ValueError)):
        registry.store(workspace.id)
    with pytest.raises((OSError, ValueError)):
        store.list_entries("", 0, 10)


def test_locate_restores_same_workspace_and_preserves_the_browsing_directory(tmp_path):
    before, mounted, wrong = [tmp_path / name for name in ("before", "mounted", "wrong")]
    before.mkdir()
    wrong.mkdir()
    registry = WorkspaceRegistry(tmp_path / "device")
    workspace = registry.open(before)
    (before / "相册").mkdir()
    registry.remember(workspace.id, "相册")
    before.rename(mounted)
    before.mkdir()  # Another volume is now using this drive slot.
    with pytest.raises((OSError, ValueError)):
        registry.locate(workspace.id, wrong)
    assert not (wrong / ".tagfile").exists()
    assert registry.get(workspace.id).root == before
    relocated = registry.locate(workspace.id, mounted)
    assert relocated.id == workspace.id
    assert relocated.available and relocated.root == mounted
    assert relocated.directory == "相册"
    assert WorkspaceRegistry(tmp_path / "device").get(workspace.id) == relocated


def test_released_store_cannot_write_after_the_same_disk_returns(tmp_path):
    before, mounted = tmp_path / "before", tmp_path / "mounted"
    before.mkdir()
    registry = WorkspaceRegistry(tmp_path / "device")
    workspace = registry.open(before)
    previous = registry.store(workspace.id)
    before.rename(mounted)
    registry.release_store(workspace.id)
    mounted.rename(before)
    assert registry.store(workspace.id).list_entries("", 0, 10)["entries"] == []
    with pytest.raises((OSError, ValueError)):
        previous.list_entries("", 0, 10)


def test_offline_pane_can_be_restored_and_offline_record_forgotten(tmp_path):
    left, right, archive, mounted = [tmp_path / name for name in ("left", "right", "archive", "mounted")]
    for path in (left, right, archive):
        path.mkdir()
    device = tmp_path / "device"
    registry = WorkspaceRegistry(device)
    left_id, right_id, archive_id = (registry.open(path).id for path in (left, right, archive))
    left.rename(mounted)
    archive.rename(tmp_path / "offline-archive")
    app = create_app(pick_folder=lambda: mounted, device_dir=device)
    context = CommandContext()

    def call(command, **params):
        return app.commands[command].handler(context=context, **params)

    assert not call("workspace.openPane", scope="active", workspaceId=left_id, side="left")["available"]
    assert call("workspace.openPane", scope="active", workspaceId=right_id, side="right")["available"]
    with pytest.raises((OSError, ValueError)):
        call("entries.list", scope="active", workspaceId=left_id, directory="", offset=0, limit=10, query="")
    call("workspace.forget", scope="active", workspaceId=archive_id)
    assert (tmp_path / "offline-archive" / ".tagfile" / "workspace.json").is_file()
    relocated = call("workspace.locate", action="open", workspaceId=left_id)
    assert relocated["id"] == left_id and relocated["available"] and Path(relocated["path"]) == mounted
    assert call("workspace.list", scope="active")["panes"] == {"left": left_id, "right": right_id}
