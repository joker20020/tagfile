"""Tagfile's update UI helpers. The Serpens plugin owns verification and installation."""

import webbrowser

from serpens import App

from .preview import render_markdown


REPOSITORY = "https://github.com/joker20020/tagfile"
LINKS = {"repository": REPOSITORY, "releases": REPOSITORY + "/releases/latest"}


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
