import pytest
from serpens.runtime import CommandContext

from tagfile.app import create_app
from tagfile.workspace.registry import WorkspaceRegistry


def test_workspaces_reopen_independently(tmp_path):
    alpha = tmp_path / "照片"
    beta = tmp_path / "项目"
    alpha.mkdir()
    beta.mkdir()
    registry = WorkspaceRegistry(tmp_path / "device")
    first = registry.open(alpha)
    second = registry.open(beta)
    assert first.id != second.id
    assert registry.open(alpha).id == first.id

    other = WorkspaceRegistry(tmp_path / "device")
    assert other.active_id == first.id
    other.forget(first.id)
    assert [space.id for space in other.list()] == [second.id]
    relocated = tmp_path / "旅行"
    alpha.rename(relocated)
    assert other.open(relocated).id == first.id


def test_offline_root_keeps_its_registry_entry(tmp_path):
    folder = tmp_path / "disk"
    folder.mkdir()
    registry = WorkspaceRegistry(tmp_path / "device")
    space = registry.open(folder)
    folder.rename(tmp_path / "moved")
    assert registry.list()[0].id == space.id
    assert not registry.list()[0].available


def test_switch_invalidates_previous_workspace_commands(tmp_path):
    directories = [tmp_path / name for name in ("A", "B")]
    for folder in directories:
        folder.mkdir()
    picks = iter(directories)
    app = create_app(pick_folder=lambda: next(picks), device_dir=tmp_path / "device")
    context = CommandContext()
    choose = app.commands["workspace.choose"].handler
    first = choose(action="open", context=context)
    second = choose(action="open", context=context)
    entries = app.commands["entries.list"].handler

    with pytest.raises(PermissionError):
        entries(scope="active", workspaceId=first["id"], directory="", offset=0,
                limit=10, query="", context=context)
    assert entries(scope="active", workspaceId=second["id"], directory="", offset=0,
                   limit=10, query="", context=context)["entries"] == []
