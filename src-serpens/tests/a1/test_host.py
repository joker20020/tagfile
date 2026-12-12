from concurrent.futures import CancelledError

import pytest
from serpens.runtime import CommandContext


def test_picker_returns_unicode_path_and_cancel_has_no_selection(tmp_path):
    from tagfile.app import create_app

    folder = tmp_path / "照片 2026"
    folder.mkdir()
    selections = iter([folder, None])
    app = create_app(pick_folder=lambda: next(selections), device_dir=tmp_path / "device")
    choose = app.commands["workspace.choose"].handler
    context = CommandContext()

    assert choose(action="open", context=context)["path"] == str(folder)
    assert choose(action="open", context=context) is None


def test_retired_session_drops_folder_selection(tmp_path):
    from tagfile.app import create_app

    context = CommandContext()

    def pick():
        context._cancelled.set()
        return tmp_path

    choose = create_app(pick_folder=pick, device_dir=tmp_path / "device").commands["workspace.choose"].handler
    with pytest.raises(CancelledError):
        choose(action="open", context=context)
