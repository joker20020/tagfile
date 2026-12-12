"""Serpens plugin entry point and capability-scoped commands."""

import platform
import sys

from .install import linux_install, windows_install
from .updater import Settings, Updater


class UpdaterPlugin:
    def __init__(self):
        self.updater = None

    def setup(self, ctx):
        self.config = ctx.config
        self.settings = Settings.load(self.config.root / "updater.toml")
        ctx.bind("updater.status", self.status)
        ctx.bind("updater.check", self.check)
        ctx.bind("updater.download", self.download, with_context=True)
        ctx.bind("updater.install", self.install, with_context=True)

    def app_ready(self, app, profile):
        system = "windows" if sys.platform == "win32" else "linux"
        if platform.machine().lower() not in ("amd64", "x86_64"):
            return
        target = f"{system}-x86_64-{self.config.mode}"

        def notify(state):
            app.emit("updater.changed", {"channel": self.settings.channel, **state})

        self.updater = Updater(self.settings, self.config.package_id, self.config.version,
                               target, profile.parent / "updates", on_change=notify)
        self.updater.start()

    def status(self, *, channel):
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
            else:
                linux_install(self.config, path, release)

        return self.updater.install(version, launch, context.app.quit)

    def shutdown(self):
        if self.updater is not None:
            self.updater.close()


def create_plugin():
    return UpdaterPlugin()
