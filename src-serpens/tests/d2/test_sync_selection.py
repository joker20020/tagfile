import json
import sys

import pytest
from serpens import CommandContext

from tagfile.app import create_app
from tagfile.workspace.registry import WorkspaceRegistry


def test_sync_scope_and_directory_chooser(tmp_path):
    registry = WorkspaceRegistry(tmp_path / "device")
    a, b = tmp_path / "A", tmp_path / "B"
    sub = b / "nested" / "子目录"
    a.mkdir()
    sub.mkdir(parents=True)
    first, second = registry.open(a), registry.open(b)
    choices = iter([sub, b, None, a, b / ".tagfile"])
    app = create_app(device_dir=tmp_path / "device", pick_folder=lambda: next(choices))
    context = CommandContext()

    def call(command, workspace, **params):
        return app.commands[command].handler(context=context, scope="active", workspaceId=workspace.id, **params)

    call("workspace.openPane", first, side="left")
    call("sync.select", second)
    assert app.commands["workspace.list"].handler(scope="active", context=context)["panes"] == {"left": first.id}
    with pytest.raises(PermissionError):
        call("jobs.list", second)
    with pytest.raises(PermissionError):
        call("sync.workspace", first, action="state", values={})
    for expected in ("nested/子目录", "", None):
        assert call("sync.workspace", second, action="chooseDirectory", values={}) == expected
    for _ in range(2):
        with pytest.raises(ValueError):
            call("sync.workspace", second, action="chooseDirectory", values={})
    rule = call("sync.workspace", second, action="policy", values={"directory": "nested/子目录", "download": False})
    assert rule == {"workspaceId": second.id, "directory": "nested/子目录", "download": False}
    call("sync.select", first)
    with pytest.raises(PermissionError):
        call("sync.workspace", second, action="policy", values={"directory": "", "download": False})
    assert call("sync.workspace", first, action="state", values={})["pending"] == 0
    b.rename(tmp_path / "offline")
    with pytest.raises(FileNotFoundError):
        call("sync.select", second)


@pytest.mark.parametrize("mode", ["brownfield", "isolation"])
@pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows WebView2")
def test_sync_and_shortcuts(mode, tmp_path, windows_host):
    device = tmp_path / "device"
    registry = WorkspaceRegistry(device)
    a, b = tmp_path / "A", tmp_path / "B"
    a.mkdir()
    (a / "target").mkdir()
    sub = b / "music"
    sub.mkdir(parents=True)
    (a / "note.txt").write_text("hello")
    registry.open(b)
    registry.open(a)
    app = create_app(device_dir=device, pick_folder=lambda: sub)
    with windows_host(app, visible=True) as host:
        main = host.windows["main"]

        def wait(js):
            host.wait(lambda: main.evaluate(js), js, timeout=6)

        def click(selector):
            main.evaluate(f"document.querySelector({json.dumps(selector)}).click(); null")

        def key(name, flags="", target="window"):
            return main.evaluate(f"""{target}.dispatchEvent(new KeyboardEvent("keydown",
                {{key: {json.dumps(name)}, bubbles:true, cancelable:true, {flags}}}))""")

        wait("!!document.querySelector('[data-entry-path]') && document.querySelector('.file-view').ariaBusy === 'false'")
        click('[data-entry-path="note.txt"]')
        assert key("Delete", target="document.querySelector('.global-search input')")
        assert not key("f", "ctrlKey:true")
        wait("document.activeElement.id.startsWith('file-search-')")
        main.evaluate("document.activeElement.value = 'note'; document.activeElement.setSelectionRange(4, 4); null")
        assert not key("f", "ctrlKey:true", "document.activeElement")
        assert main.evaluate("document.activeElement.selectionStart === 0 && document.activeElement.selectionEnd === 4")
        assert key("c", "ctrlKey:true", "document.activeElement")
        assert not key("Enter", "altKey:true", "document.querySelector('.entry-button')")
        wait("!!document.querySelector('.entry-panel')")
        assert not key(",", "ctrlKey:true")
        wait("!!document.querySelector('.shortcuts')")
        click(".shortcuts [data-slot=accordion-trigger]")
        wait("document.querySelector('[data-shortcut=search]').offsetHeight > 0")
        click("[data-shortcut=search]")
        key("o", "ctrlKey:true", "document.activeElement")
        wait("document.body.innerText.includes('已用于')")
        key("k", "ctrlKey:true", "document.activeElement")
        wait("document.querySelector('[data-shortcut=search]').innerText.includes('Ctrl+K')")
        assert main.evaluate("JSON.parse(localStorage.getItem('tagfile.shortcuts.v1')).search === 'Ctrl+K'")
        assert key("f", "ctrlKey:true")
        assert not key("k", "ctrlKey:true")
        wait("document.activeElement.id.startsWith('file-search-')")
        assert not key("k", "ctrlKey:true", "document.activeElement")
        assert not key("f", "ctrlKey:true", "document.activeElement")
        click('[data-view="devices"]')
        wait("!!document.querySelector('#workspace-sync') && document.querySelector('.sync-view').ariaBusy === 'false'")
        click(".sync-space button")
        wait("!!document.querySelector('.sync-spaces [role=option]')")
        main.evaluate("""Array.from(document.querySelectorAll('.sync-spaces [role=option]'))
                      .find(item => item.textContent.trim().startsWith('B')).click(); null""")
        wait("document.querySelector('#workspace-sync')?.innerText.includes('B')")
        main.evaluate("""Array.from(document.querySelectorAll('.sync-view [data-slot=accordion-trigger]'))
                      .find(item => item.textContent.includes('选择性同步')).click(); null""")
        wait("document.querySelector('.sync-address button')?.offsetHeight > 0")
        click(".sync-address button")
        wait("document.querySelector('.sync-address input')?.value === 'music'")
        assert main.evaluate("document.querySelector('.sync-address input').readOnly")
        click(".sync-mode button:last-child")
        wait("document.querySelector('.connection-card').textContent.includes('中继服务器设置')")
        assert not main.evaluate("document.querySelector('.connection-card').textContent.includes('本机监听')")
        click(".connection-card [data-slot=accordion-trigger]")
        wait("!!document.querySelector('.connection-card input[readonly]')")
        click('[data-view="files"]')
        wait("document.querySelector('#active-folder').innerText.endsWith('A')")
        click('[data-pane="left"] [data-entry-path="note.txt"]')
        wait("!document.querySelector('.sync-spaces')?.offsetHeight")
        assert not key("F2")
        wait("document.querySelector('[data-slot=dialog-content] input')?.value === 'note.txt'")
        assert key("Delete")
        click("[data-slot=dialog-close]")
        wait("!Array.from(document.querySelectorAll('[data-slot=dialog-overlay]')).some(el => el.offsetHeight)")
        assert not key("c", "ctrlKey:true")
        assert not key("F6")
        wait("document.querySelector('.pane-focused')?.dataset.pane === 'right'")
        main.evaluate("""document.querySelector('[data-pane="right"] [data-entry-path="target"]')
                      .dispatchEvent(new MouseEvent("dblclick", {bubbles:true})); null""")
        wait("!document.querySelector('[data-pane=right] [data-entry-path]') && document.querySelector('.file-view').ariaBusy === 'false'")
        assert not key("v", "ctrlKey:true")
        host.wait(lambda: (a / "target/note.txt").exists(), "paste in the focused pane")
        assert (a / "target/note.txt").read_text() == "hello"
        assert (a / "note.txt").exists()
