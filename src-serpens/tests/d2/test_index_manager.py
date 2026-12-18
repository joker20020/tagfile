import json
import sys
from threading import Event

import pytest

from tagfile.app import create_app
from tagfile.workspace.registry import WorkspaceRegistry
from tagfile.workspace.search_index import SearchIndex


@pytest.mark.parametrize("mode", ["brownfield", "isolation"])
@pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows WebView2")
def test_rebuild_another_workspace_from_manager(mode, tmp_path, windows_host, monkeypatch, request):
    device = tmp_path / "profile"
    registry = WorkspaceRegistry(device)
    active, other, removed = (tmp_path / name for name in ("primary", "other", "offline"))
    for folder in (active, other, removed):
        folder.mkdir()
    (active / "current.txt").touch()
    (other / "folder").mkdir()
    (other / "folder" / "note.md").touch()
    invalid = other / "bad\udc6d\udc73\udc79\udc73"
    invalid.touch()
    request.addfinalizer(lambda: invalid.unlink(missing_ok=True))
    offline = registry.open(removed).id
    removed.rename(tmp_path / "detached")
    target = registry.open(other).id
    registry.open(active)
    resume = Event()
    original = SearchIndex.rebuild

    def delayed(self, progress=None, **kwargs):
        if self.store.workspace_id == target:
            progress(1, 0)
            assert resume.wait(20)
        return original(self, progress, **kwargs)

    monkeypatch.setattr(SearchIndex, "rebuild", delayed)
    app = create_app(device_dir=device, pick_folder=lambda: other / "folder")
    with windows_host(app, visible=False) as host:
        window = host.windows["main"]

        def wait(expression):
            host.wait(lambda: window.evaluate(expression), expression)

        def element(selector):
            return "document.querySelector(" + json.dumps(selector) + ")"

        def click(selector):
            item = element(selector)
            wait(f"!!{item} && !{item}.disabled")
            window.evaluate(f"{item}.click(); null")

        current = element('[data-pane="left"] [data-entry-path="current.txt"]')
        wait(f"!!{current}")
        click('[data-view="workspaces"]')
        row = f'.workspace-settings-row[data-workspace="{target}"] '
        absent = f'.workspace-settings-row[data-workspace="{offline}"] '
        wait("!!" + element(absent + '[data-state="offline"]'))
        assert not window.evaluate("!!" + element(absent + ".index-rebuild"))
        wait("!!" + element(row + '[data-state="missing"]'))
        try:
            click(row + ".index-rebuild")
            wait("!!" + element(row + '[data-state="rebuilding"]'))
            wait("!!" + element(row + "small"))
            assert window.evaluate(element(row + ".index-rebuild") + ".disabled")
        finally:
            resume.set()
        wait("!!" + element(row + '[data-state="ready"]'))
        wait(element(row + "small") + "?.textContent.includes('跳过了 1 个') === true")
        assert invalid.is_file()
        assert window.evaluate(element(row + "[data-index-count]") + ".textContent.trim()") == "2"
        assert window.evaluate("parseFloat(" + element(row + "[data-index-size]") + ".textContent) > 0")
        assert window.evaluate(element(row + "[data-index-updated]") + ".textContent.trim()") != "—"
        assert window.evaluate(element(row + "[data-usn]") + ".dataset.usn") in ("enabled", "pending", "unavailable")
        assert window.evaluate("""Array.from(document.querySelectorAll('.workspace-settings-row, .index-summary'))
            .every(item => item.scrollWidth <= item.clientWidth + 1)""")
        click(row + ".index-rules")
        wait("document.querySelector('.index-development [role=checkbox]')?.ariaChecked === 'false'")
        click(".index-development [role=checkbox]")
        click(".choose-exclusion")
        wait("!!document.querySelector('.index-rules-form li [title=folder]')")
        window.evaluate("""{ const area=document.querySelector('#index-patterns')
            area.value='*.tmp'; area.dispatchEvent(new Event('input', {bubbles:true})) }; null""")
        click(".index-rules-form button[type=submit]")
        wait(element(row + "[data-index-count]") + ".textContent.trim() === '0'")
        wait("!!" + element(row + '[data-state="ready"]'))
        assert (other / "folder" / "note.md").exists()
        click(row + ".index-rules")
        wait("document.querySelector('#index-patterns')?.value === '*.tmp'")
        assert window.evaluate("document.querySelector('.index-development [role=checkbox]').ariaChecked === 'true'")
        click("[data-slot=dialog-close]")
        wait("!document.querySelector('.index-rules-form')")
        click(row + ".index-compact")
        wait("!!" + element(row + ".index-reclaimed"))
        assert not window.evaluate("!!" + element(absent + ".index-compact"))
        click('[data-view="files"]')
        wait(f"!!{current}")
