import asyncio
from pathlib import Path
import sys

from serpens import App

from .platform.resident_tray import install_resident_tray

from .workspace.records import read_json, write_json


def _minimize_to_taskbar():
    # With a static menu_window Serpens 0.4 routes Window.minimize() to the tray.
    if sys.platform == "win32":
        from .platform.windows import minimize_main_window
        return minimize_main_window()
    if sys.platform == "linux":
        from gi.repository import Gtk

        for window in Gtk.Window.list_toplevels():
            if window.get_title() == "Tagfile" and window.get_resizable() and window.get_visible():
                window.minimize()
                return True
    return False


def register_tray_settings(app: App, device_dir: Path) -> None:
    install_resident_tray()
    path = device_dir / "desktop-settings.json"

    @app.command("desktop.minimize", permission="desktop:taskbar", scope="scope",
                 params={"scope": str}, with_context=True)
    async def minimize(*, scope, context):
        if not context.window or context.window.label != "main":
            raise PermissionError("Only the main window can minimize to the taskbar")
        return await asyncio.wrap_future(context.window.run_on_ui(_minimize_to_taskbar))

    @app.command("settings.tray.get", permission="settings:tray", scope="scope", params={"scope": str})
    def get_tray_setting(*, scope):
        try:
            settings = read_json(path)
        except (OSError, ValueError):
            settings = {}
        # Preserve the existing setting on upgrade from v0.3.2.
        return {"enabled": isinstance(settings, dict) and settings.get("minimizeToTray") is True}

    @app.command("settings.tray.set", permission="settings:tray", scope="scope",
                 params={"scope": str, "enabled": bool})
    def set_tray_setting(*, scope, enabled):
        write_json(path, {"minimizeToTray": enabled})
        return {"enabled": enabled}
