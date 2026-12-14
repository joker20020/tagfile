from importlib import import_module
from pathlib import Path
import sys

from serpens.__main__ import _host, load_app
from serpens.config import ProjectConfig
from serpens.plugins import prepare_plugins

from tagfile.app import create_app


def test_tray_preference_is_saved_and_applied_when_the_desktop_restarts(tmp_path, monkeypatch):
    windows = sys.platform == "win32"
    monkeypatch.setenv("LOCALAPPDATA" if windows else "XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setattr(sys, "path", list(sys.path))
    platform = "windows" if windows else "linux"
    native_module = import_module(f"serpens.host.{platform}")
    host_name = "WindowsApp" if windows else "LinuxApp"
    monkeypatch.setattr(native_module, host_name, getattr(native_module, host_name))
    config = ProjectConfig.load(Path(__file__).resolve().parents[2])
    loader = tmp_path / "WebView2Loader.dll"
    loader.touch()

    def new_session():
        app = load_app(config)
        with prepare_plugins(config, app, platform=platform).activate(app) as plugins:
            host = _host(config, app, tmp_path / "desktop", loader, plugins)
        return app, host

    app, host = new_session()
    get = app.commands["settings.tray.get"].handler
    set_enabled = app.commands["settings.tray.set"].handler
    assert get(scope="device") == {"enabled": False, "restartRequired": False}
    assert host.config.minimize_to_tray is False
    assert set_enabled(scope="device", enabled=True) == {"enabled": True, "restartRequired": True}
    assert get(scope="device") == {"enabled": True, "restartRequired": True}
    assert host.config.minimize_to_tray is False

    app, host = new_session()
    assert app.commands["settings.tray.get"].handler(scope="device") == {"enabled": True, "restartRequired": False}
    assert host.config.minimize_to_tray is True
    assert app.commands["settings.tray.set"].handler(scope="device", enabled=False) == {
        "enabled": False, "restartRequired": True,
    }

    app, host = new_session()
    assert app.commands["settings.tray.get"].handler(scope="device") == {"enabled": False, "restartRequired": False}
    assert host.config.minimize_to_tray is False


def test_invalid_saved_tray_preference_uses_default(tmp_path):
    path = tmp_path / "desktop-settings.json"
    path.write_text('{"minimizeToTray": "false"}', encoding="utf-8")
    app = create_app(device_dir=tmp_path)
    get = app.commands["settings.tray.get"].handler

    assert get(scope="device") == {"enabled": False, "restartRequired": False}
