"""Tagfile's update UI helpers. The Serpens plugin owns verification and installation."""

import os
import webbrowser

from serpens import App

from .preview import render_markdown


REPOSITORY = "https://github.com/joker20020/tagfile"
LINKS = {"repository": REPOSITORY, "releases": REPOSITORY + "/releases/latest"}


def download_progress(app):
    # serpens-updater 0.1.0 exposes neither a progress event nor a Python
    # service. Read its bound instance without changing the downloader.
    command = app.commands.get("updater.status")
    plugin = getattr(getattr(command, "handler", None), "__self__", None)
    client = getattr(plugin, "updater", None)
    release = getattr(client, "release", None)
    if not release or client.status()["state"] != "downloading":
        return {}
    suffix = {"windows": ".exe", "linux": ".deb"}.get(client.target.split("-")[0])
    if not suffix:
        return {}
    try:
        # Multiple staging files (e.g. after a crash) are ambiguous.
        paths = list(client.cache.glob(f"{release.version}-*{suffix}"))
        if len(paths) != 1 or paths[0].is_symlink() or not paths[0].is_file():
            return {}
        # On Windows directory entries can report stale sizes until close.
        with paths[0].open("rb") as stream:
            size = stream.seek(0, os.SEEK_END)
    except OSError:
        return {}
    return {"version": release.version, "downloaded": size, "total": release.size}


def register_update_settings(app: App):
    @app.command("settings.updates.open", permission="settings:updates", scope="page", params={"page": str})
    def open_page(*, page):
        # WebView2 blocks new windows. Only open the two fixed project URLs.
        return page in LINKS and webbrowser.open(LINKS[page])

    @app.command("settings.updates.notes", permission="settings:updates", scope="scope",
                 params={"scope": str, "notes": str})
    def render_notes(*, scope, notes):
        # The signed manifest allows 4096 Unicode characters.
        return render_markdown(notes[:4096].encode("utf-8"), limit=16384)

    @app.command("settings.updates.progress", permission="settings:updates", scope="scope", params={"scope": str})
    def progress(*, scope):
        return download_progress(app)
