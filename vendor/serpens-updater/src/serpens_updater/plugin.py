"""Serpens plugin entry point and capability-scoped commands."""

import json
import platform
import sys

from .install import linux_install, windows_install
from .updater import Settings, Updater


def _managed(config, system):
    manifest = config.root.parent / "manifest.json"
    if not manifest.is_file():
        return False
    try:
        kind = json.loads(manifest.read_bytes())["installation"]["format"]
    except (OSError, ValueError, TypeError, KeyError):
        return True
    return kind not in {"windows": ("installer",), "linux": ("deb",),
                        "macos": ("app", "dmg")}[system]


class UpdaterPlugin:
    def __init__(self):
        self.updater = None
        self.disabled = False

    def setup(self, ctx):
        self.config = ctx.config
        self.settings = Settings.load(self.config.root / "updater.toml")
        ctx.bind("updater.status", self.status)
        ctx.bind("updater.check", self.check)
        ctx.bind("updater.download", self.download, with_context=True)
        ctx.bind("updater.install", self.install, with_context=True)

    def app_ready(self, app, profile):
        system = {"win32": "windows", "darwin": "macos", "linux": "linux"}[sys.platform]
        arch = platform.machine().lower()
        if arch == "amd64":
            arch = "x86_64"
        self.disabled = _managed(self.config, system)
        if self.disabled or (arch != "x86_64" and (system, arch) != ("macos", "arm64")):
            return
        target = f"{system}-{arch}-{self.config.mode}"

        def notify(state):
            app.emit("updater.changed", {"channel": self.settings.channel, **state})

        self.updater = Updater(self.settings, self.config.package_id, self.config.version,
                               target, profile.parent / "updates", on_change=notify)
        self.updater.start()

    def status(self, *, channel):
        if self.disabled:
            return {"state": "disabled", "error": "managed_installation", "version": "", "notes": ""}
        if self.updater is None:
            return {"state": "idle", "error": "", "version": "", "notes": ""}
        if channel != self.settings.channel:
            return self.updater.result("error", "wrong_channel")
        return self.updater.status()

    def check(self, *, channel):
        if self.updater is None or channel != self.settings.channel:
            return self.status(channel=channel)
        return self.updater.check()

    def download(self, *, channel, context):
        if self.updater is None or channel != self.settings.channel:
            return self.status(channel=channel)
        return self.updater.download(context.check_cancelled)

    def install(self, *, channel, version, context):
        if self.updater is None or channel != self.settings.channel:
            return self.status(channel=channel)

        def launch(path, release):
            context.check_cancelled()
            if sys.platform == "win32":
                windows_install(self.config, path)
            elif sys.platform == "darwin":
                from .macos_install import macos_install
                macos_install(self.config, path, release)
            else:
                linux_install(self.config, path, release, self.settings)

        return self.updater.install(version, launch, context.app.quit)

    def shutdown(self):
        if self.updater is not None:
            self.updater.close()


def create_plugin():
    return UpdaterPlugin()
