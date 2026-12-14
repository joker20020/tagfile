from dataclasses import replace
from importlib import import_module
from pathlib import Path
import sys

from serpens import App

from .workspace.records import read_json, write_json


def _enable_native_tray(app: App) -> None:
    if sys.platform == "win32":
        module, host_name = "serpens.host.windows", "WindowsApp"
    elif sys.platform == "linux":
        module, host_name = "serpens.host.linux", "LinuxApp"
    else:
        return

    # Serpens 0.2.0 loads the static project config in the host constructor.
    # Override this app's copy before the host creates its native windows.
    native = import_module(module)
    host_type = getattr(native, host_name)

    class TrayEnabledHost(host_type):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            if kwargs["commands"] is app.commands:
                self.config = replace(self.config, minimize_to_tray=True)
                setattr(native, host_name, host_type)

    setattr(native, host_name, TrayEnabledHost)


def register_tray_settings(app: App, device_dir: Path, *, apply_at_startup: bool) -> None:
    path = device_dir / "desktop-settings.json"

    def read_enabled() -> bool:
        try:
            settings = read_json(path)
        except (OSError, ValueError):
            return False
        return isinstance(settings, dict) and settings.get("minimizeToTray") is True

    startup_enabled = read_enabled()
    if apply_at_startup and startup_enabled:
        _enable_native_tray(app)

    def status(enabled: bool) -> dict[str, bool]:
        return {"enabled": enabled, "restartRequired": enabled != startup_enabled}

    @app.command("settings.tray.get", permission="settings:tray", scope="scope", params={"scope": str})
    def get_tray_setting(*, scope):
        return status(read_enabled())

    @app.command("settings.tray.set", permission="settings:tray", scope="scope",
                 params={"scope": str, "enabled": bool})
    def set_tray_setting(*, scope, enabled):
        write_json(path, {"minimizeToTray": enabled})
        return status(enabled)
