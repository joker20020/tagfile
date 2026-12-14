from pathlib import Path

import pytest
from serpens.config import ProjectConfig


@pytest.fixture
def windows_host(tmp_path, mode):
    """Use the same SDK loader as the installed CLI, including its optional path override."""
    from serpens.host.webview2_loader import resolve_loader
    from serpens.host.windows import WindowsApp

    root = Path(__file__).resolve().parents[1]
    if not (root / mode / "index.html").is_file():
        pytest.skip(f"Stage the {mode} frontend with npm run serpens -- dev --verify --mode {mode}")
    config = ProjectConfig.load(root, mode=mode)

    def open_host(app, *, visible):
        # Tests supply custom app factories and pickers, so bind the desktop commands here.
        app._bind_desktop(config)
        return WindowsApp(resolve_loader(), root, tmp_path / "webview", mode,
                          commands=app.commands, topics=app.topics, visible=visible)

    return open_host
