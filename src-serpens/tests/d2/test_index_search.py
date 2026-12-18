import json
from threading import Event
import sys

import pytest

from tagfile.app import create_app
from tagfile.workspace.registry import WorkspaceRegistry
from tagfile.workspace.search_index import SearchIndex


@pytest.mark.parametrize("mode", ["brownfield", "isolation"])
@pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows WebView2")
def test_tag_library_and_navigation_during_search(mode, tmp_path, windows_host, monkeypatch):
    root = tmp_path / "volume"
    (root / "VMs").mkdir(parents=True)
    (root / "VMs" / "drive.vhdx").touch()
    (root / "other.txt").touch()
    device = tmp_path / "profile"
    WorkspaceRegistry(device).open(root)
    app = create_app(device_dir=device)
    waiting, resume = Event(), Event()
    original = SearchIndex.find

    def slow_search(self, *args, **kwargs):
        waiting.set()
        assert resume.wait(15)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(SearchIndex, "find", slow_search)
    with windows_host(app, visible=False) as host:
        window = host.windows["main"]

        def wait(expression):
            host.wait(lambda: window.evaluate(expression), expression)

        def click(selector, event="click"):
            el = "document.querySelector(" + json.dumps(selector) + ")"
            wait(f"!!{el} && !{el}.disabled")
            window.evaluate(f"{el}.dispatchEvent(new MouseEvent('{event}', {{bubbles:true}})); null")

        folder = '[data-pane="left"] [data-entry-path="VMs"]'
        click(folder)
        click('[data-pane="left"] [aria-label="条目详情"]')
        click('.catalog-toggle')
        wait("!!document.querySelector('.catalog-tabs')")
        window.evaluate("""{const input = document.querySelector('.detail-tag-form input')
            input.value='virtual machine'; input.dispatchEvent(new Event('input', {bubbles:true}))}; null""")
        click('.detail-tag-form button[type=submit]')
        wait("document.querySelector('.catalog-tag')?.textContent.trim() === 'virtual machine'")
        try:
            click('.catalog-tag')
            host.wait(waiting.is_set, 'tag query submitted')
            assert window.evaluate("""document.querySelector('.file-view').ariaBusy === 'false'
                && !document.querySelector('[aria-label="新建文件夹"]').disabled
                && !document.querySelector('.global-search input').disabled""")
            click('[aria-label="关闭标签库"]')
            click(folder, 'dblclick')
            wait("""!!document.querySelector('[data-pane="left"] [data-entry-path="VMs/drive.vhdx"]')""")
        finally:
            resume.set()
        click('[aria-label="新建文件夹"]')
        wait("!!document.querySelector('[role=dialog] input')")
        assert window.evaluate("document.querySelector('.global-search input').value === ''")
