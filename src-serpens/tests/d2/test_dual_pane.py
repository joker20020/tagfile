import json
import os
from pathlib import Path
import sys
from uuid import uuid4

import pytest
from serpens.config import ProjectConfig

from tagfile.app import create_app
from tagfile.workspace.registry import WorkspaceRegistry


@pytest.mark.parametrize("mode", ["brownfield", "isolation"])
@pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows WebView2")
def test_dual_pane_copies_in_both_directions_and_opens_a_bottom_panel(mode, tmp_path):
    from serpens.host.windows import WindowsApp

    loader = os.environ.get("SERPENS_WEBVIEW2_LOADER")
    if not loader:
        pytest.skip("Set SERPENS_WEBVIEW2_LOADER for real WebView2 tests")
    root = tmp_path / "workspace"
    left, right = root / "项目", root / "归档"
    inbox = left / "收件"
    inbox.mkdir(parents=True)
    right.mkdir()
    (left / "计划.txt").write_text("source text", encoding="utf-8")
    (right / "回执.txt").write_text("right side", encoding="utf-8")
    (inbox / "回执.txt").write_text("keep existing", encoding="utf-8")
    (left / "笔记").mkdir()
    (left / "笔记/当天.txt").write_text("nested file", encoding="utf-8")
    registry = WorkspaceRegistry(tmp_path / "device")
    store = registry.store(registry.open(root).id)
    [plan] = store.list_entries("项目", 0, 20, "计划.txt")["entries"]
    store.tag(plan["id"], "跟进", str(uuid4()), plan["revision"])
    app = create_app(device_dir=tmp_path / "device")
    project = Path(__file__).resolve().parents[2]
    app._bind_desktop(ProjectConfig.load(project, mode=mode))
    with WindowsApp(Path(loader), project, tmp_path / "webview", mode,
                    commands=app.commands, topics=app.topics, visible=True) as host:
        window = host.windows["main"]

        def has(selector):
            return window.evaluate(f"Boolean(document.querySelector({json.dumps(selector)}))")

        def interact(selector, event="click"):
            assert window.evaluate(f"""(() => {{
              const item = document.querySelector({json.dumps(selector)});
              if (!item || item.disabled) return false;
              item.dispatchEvent(new MouseEvent({json.dumps(event)}, {{bubbles: true}}));
              return true;
            }})()""")

        def entry(pane, path):
            return f'[data-pane="{pane}"] [data-entry-path="{path}"]'

        def ready(selector):
            return has(selector) and window.evaluate('document.querySelector(".file-view").getAttribute("aria-busy") === "false"')

        def drag(source, target):
            window.evaluate(f"""(() => {{
              const dataTransfer = new DataTransfer();
              const source = document.querySelector({json.dumps(source)});
              const target = document.querySelector({json.dumps(target)});
              source.dispatchEvent(new DragEvent('dragstart', {{bubbles: true, cancelable: true, dataTransfer}}));
              target.dispatchEvent(new DragEvent('dragover', {{bubbles: true, cancelable: true, dataTransfer}}));
              target.dispatchEvent(new DragEvent('drop', {{bubbles: true, cancelable: true, dataTransfer}}));
              source.dispatchEvent(new DragEvent('dragend', {{bubbles: true, dataTransfer}}));
              return true;
            }})()""")

        host.wait(lambda: has('#active-folder'), "workspace mounted")
        assert has('.dual-toggle'), "the dual pane switch must be available in the file view"
        if not has('[data-pane="right"]'):
            interact('.dual-toggle')
        host.wait(lambda: has(entry('left', '项目')) and ready(entry('right', '归档')), "two file panes")
        interact(entry('left', '项目'), 'dblclick')
        host.wait(lambda: ready(entry('left', '项目/计划.txt')), "left pane navigation")
        interact(entry('right', '归档'), 'dblclick')
        host.wait(lambda: ready(entry('right', '归档/回执.txt')), "right pane navigation")

        drag(entry('left', '项目/计划.txt'), '[data-pane="right"]')
        host.wait(lambda: ready(entry('right', '归档/计划.txt')), "copied file and refreshed the target pane")
        assert (left / "计划.txt").read_text(encoding="utf-8") == (right / "计划.txt").read_text(encoding="utf-8")
        [copied] = store.list_entries("归档", 0, 20, "+跟进")["entries"]
        assert copied["id"] != plan["id"]

        drag(entry('right', '归档/回执.txt'), '[data-pane="left"]')
        host.wait(lambda: ready(entry('left', '项目/回执.txt')), "copy back to the left")
        drag(entry('left', '项目/笔记'), '[data-pane="right"]')
        host.wait(lambda: ready(entry('right', '归档/笔记')), "directory copy")
        assert (right / "笔记/当天.txt").is_file()
        assert (left / "笔记/当天.txt").is_file()

        drag(entry('right', '归档/回执.txt'), entry('left', '项目/收件'))
        interact('[data-view="jobs"]')
        host.wait(lambda: window.evaluate('document.querySelector(".job-panel")?.textContent.includes("失败")'),
                  "same-name copy is reported as failed")
        assert (inbox / "回执.txt").read_text(encoding="utf-8") == "keep existing"
        interact('[data-view="files"]')

        host.wait(lambda: ready(entry('right', '归档/计划.txt')), "return to the file view")
        interact(entry('right', '归档/计划.txt'))
        interact('[data-pane="right"] [aria-label="条目详情"]')
        host.wait(lambda: window.evaluate('document.querySelector(".entry-panel")?.textContent.includes("跟进")'),
                  "details in the bottom panel")
        host.wait(lambda: window.evaluate(
            'document.querySelector(".entry-panel").getBoundingClientRect().top - document.querySelector(".file-view").getBoundingClientRect().bottom >= 8'
        ), "a visible gutter separates the file view and bottom panel")
        assert window.evaluate(
            'document.querySelector(\'[data-pane="right"]\').getBoundingClientRect().left - document.querySelector(\'[data-pane="left"]\').getBoundingClientRect().right >= 8'
        )
        interact('.entry-panel [aria-label="关闭底部面板"]')
        host.wait(lambda: not has(".entry-panel"), "dismiss the bottom panel")
        interact('.dual-toggle')
        host.wait(lambda: not has('[data-pane="right"]'), "switch back to a single file pane")


@pytest.mark.parametrize("mode", ["brownfield", "isolation"])
@pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows WebView2")
def test_file_context_menu_and_sidebar(mode, tmp_path):
    from serpens.host.windows import WindowsApp

    loader = os.environ.get("SERPENS_WEBVIEW2_LOADER")
    if not loader:
        pytest.skip("Set SERPENS_WEBVIEW2_LOADER for real WebView2 tests")
    root = tmp_path / "workspace"
    target = root / "归档"
    target.mkdir(parents=True)
    (root / "计划.txt").write_text("source", encoding="utf-8")
    device = tmp_path / "device"
    WorkspaceRegistry(device).open(root)
    app = create_app(device_dir=device)
    project = Path(__file__).resolve().parents[2]

    app._bind_desktop(ProjectConfig.load(project, mode=mode))
    with WindowsApp(Path(loader), project, tmp_path / "webview", mode,
                    commands=app.commands, topics=app.topics, visible=True) as host:
        window = host.windows["main"]

        def visible(selector):
            return window.evaluate(f"Boolean(document.querySelector({json.dumps(selector)})?.getClientRects().length)")

        def click(selector):
            window.evaluate(f"document.querySelector({json.dumps(selector)}).click(); null")

        def idle():
            return window.evaluate('document.querySelector(".file-view").getAttribute("aria-busy") === "false"')

        def command(selector, name, *, keyboard=False):
            host.wait(idle, "file commands ready")
            event = "new KeyboardEvent('keydown', {key: 'F10', shiftKey: true, bubbles: true, cancelable: true})" if keyboard else (
                "new MouseEvent('contextmenu', {bubbles: true, cancelable: true, clientX: 150, clientY: 160})"
            )
            window.evaluate(f"document.querySelector({json.dumps(selector)}).dispatchEvent({event}); null")
            item = f'.file-context-menu [data-file-command="{name}"]'
            host.wait(lambda: visible(item), f"context menu command {name}")
            click(item)

        original = '[data-pane="left"] [data-entry-path="计划.txt"]'
        archive = '[data-pane="right"] [data-entry-path="归档"]'
        archived_plan = '[data-pane="right"] [data-entry-path="归档/计划.txt"]'
        host.wait(lambda: visible(original) and visible(archive) and idle(), "mounted file panes")
        assert visible('.app-sidebar [data-view="files"]')
        if not window.evaluate('document.querySelector(".sidebar-toggle").getAttribute("aria-expanded") === "true"'):
            click('.sidebar-toggle')
        click('.sidebar-toggle')
        host.wait(lambda: window.evaluate('document.querySelector(".sidebar-toggle").getAttribute("aria-expanded") === "false"'),
                  "collapse left navigation")

        command(original, "details", keyboard=True)
        host.wait(lambda: visible('.entry-panel .detail-header'), "details from the context menu")
        click('.entry-panel [aria-label="关闭底部面板"]')
        host.wait(lambda: window.evaluate('document.querySelector(".app-sidebar").scrollWidth <= document.querySelector(".app-sidebar").clientWidth'),
                  "collapsed sidebar has no horizontal overflow")
        command(original, "rename")
        host.wait(lambda: visible('input[aria-label="新名称"]'), "rename has a name-only input")
        click('.el-dialog__headerbtn')
        host.wait(lambda: not visible('input[aria-label="新名称"]'), "close rename")
        command(original, "move")
        host.wait(lambda: visible('input[aria-label="目标文件夹"]'), "move has a destination folder input")
        click('.el-dialog__headerbtn')
        host.wait(lambda: not visible('input[aria-label="目标文件夹"]'), "close move")
        command(original, "analyze")
        host.wait(lambda: visible('.el-dialog [aria-label="分析范围"]'), "open AI analysis from the file")
        assert visible('.file-view') and not visible('.tool-view .ai-view')
        assert window.evaluate('document.querySelector(\'.el-dialog [aria-label="分析范围"]\').textContent.includes("计划.txt")')
        window.evaluate('Array.from(document.querySelectorAll(".el-dialog__headerbtn")).find(e => e.getClientRects().length).click(); null')
        host.wait(lambda: not visible('.el-dialog [aria-label="分析范围"]'), "close contextual analysis")
        command(original, "copy")
        host.wait(lambda: visible('.el-notification'), "an operation toast appears")
        command(archive, "paste")
        host.wait(lambda: (target / "计划.txt").is_file(), "paste copies into the right-clicked directory")
        assert (root / "计划.txt").is_file()
        host.wait(lambda: not visible('.el-notification'), "operation toast dismisses automatically")

        command(original, "cut")
        command(archive, "paste")
        host.wait(lambda: visible('.el-notification.error'), "moving onto a same-name entry is reported")
        assert (root / "计划.txt").is_file()
        with_new_name = root / "记录.txt"
        with_new_name.write_text("other", encoding="utf-8")
        click('[data-pane="left"] [aria-label="刷新"]')
        record = '[data-pane="left"] [data-entry-path="记录.txt"]'
        host.wait(lambda: visible(record), "new file appears")
        command(record, "cut")
        command(archive, "paste")
        host.wait(lambda: (target / "记录.txt").is_file() and not with_new_name.exists(), "cut moves into the target")

        host.wait(idle, "move finished")
        window.evaluate(f"document.querySelector({json.dumps(archive)}).dispatchEvent(new MouseEvent('dblclick', {{bubbles: true}})); null")
        host.wait(lambda: visible(archived_plan), "open destination folder")
        command(archived_plan, "recycle")
        host.wait(lambda: visible('.el-message-box__btns .el-button--primary'), "confirm recoverable deletion")
        click('.el-message-box__btns .el-button--primary')
        host.wait(lambda: not (target / "计划.txt").exists(), "delete the selected file")
        assert (root / "计划.txt").is_file()
        host.wait(idle, "recycle action complete")
        click('[aria-label="更多空间操作"]')
        host.wait(lambda: window.evaluate('''(() => {
          const item = [...document.querySelectorAll(".el-dropdown-menu__item")]
            .find(node => node.textContent.trim() === "回收区" && node.getClientRects().length);
          if (!item) return false;
          item.click();
          return true;
        })()'''), "open the recycle bin")
        host.wait(lambda: window.evaluate('''(() => {
          const button = [...document.querySelectorAll(".el-dialog button")]
            .find(node => node.textContent.trim() === "永久删除" && node.getClientRects().length);
          if (!button) return false;
          button.click();
          return true;
        })()'''), "choose permanent deletion")
        host.wait(lambda: window.evaluate('document.querySelector(".el-message-box__btns .el-button--primary")?.textContent.includes("永久删除")'),
                  "confirm permanent deletion")
        click('.el-message-box__btns .el-button--primary')
        host.wait(lambda: window.evaluate('[...document.querySelectorAll(".el-dialog")].some(node => node.textContent.includes("回收区为空"))'),
                  "the permanently deleted record is gone")
        assert (root / "计划.txt").is_file()


@pytest.mark.parametrize("mode", ["brownfield", "isolation"])
@pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows WebView2")
def test_panes_open_different_workspaces_and_transfer_entries(mode, tmp_path):
    from serpens.host.windows import WindowsApp

    loader = os.environ.get("SERPENS_WEBVIEW2_LOADER")
    if not loader:
        pytest.skip("Set SERPENS_WEBVIEW2_LOADER for real WebView2 tests")
    left, right = tmp_path / "项目甲", tmp_path / "项目乙"
    left.mkdir()
    right.mkdir()
    (left / "资料.txt").write_text("左栏", encoding="utf-8")
    (right / "回执.txt").write_text("右栏", encoding="utf-8")
    device = tmp_path / "device"
    registry = WorkspaceRegistry(device)
    right_store = registry.store(registry.open(right).id)
    left_store = registry.store(registry.open(left).id)
    [entry] = left_store.list_entries("", 0, 10)["entries"]
    left_store.tag(entry["id"], "保留标签", str(uuid4()), entry["revision"])
    app = create_app(device_dir=device)
    project = Path(__file__).resolve().parents[2]

    app._bind_desktop(ProjectConfig.load(project, mode=mode))
    with WindowsApp(Path(loader), project, tmp_path / "webview", mode,
                    commands=app.commands, topics=app.topics, visible=True) as host:
        window = host.windows["main"]

        def visible(selector):
            return window.evaluate(f"Boolean(document.querySelector({json.dumps(selector)})?.getClientRects().length)")

        def click(selector):
            window.evaluate(f"document.querySelector({json.dumps(selector)}).click(); null")

        def choose_right():
            return window.evaluate('''(() => {
              const option = [...document.querySelectorAll(".el-select-dropdown__item")]
                .find(node => node.textContent.trim() === "项目乙" && node.getClientRects().length);
              if (!option) return false;
              option.click();
              return true;
            })()''')

        left_item = '[data-pane="left"] [data-entry-path="资料.txt"]'
        right_item = '[data-pane="right"] [data-entry-path="回执.txt"]'
        host.wait(lambda: visible(left_item) and visible('[aria-label="右栏工作空间"]'), "both workspace selectors")
        host.wait(lambda: window.evaluate('document.querySelector(".file-view").getAttribute("aria-busy") === "false"'),
                  "workspace initialization complete")
        click('[data-pane="right"] .pane-workspace .el-select__wrapper')
        host.wait(choose_right, "select a different workspace in the right pane")
        host.wait(lambda: visible(right_item), "right pane displays project B")
        host.wait(lambda: window.evaluate('document.querySelector(".file-view").getAttribute("aria-busy") === "false"'),
                  "right workspace finished loading")
        assert visible(left_item)
        click(left_item)
        click('[data-pane="left"] [aria-label="复制到另一栏"]')
        host.wait(lambda: visible('[data-pane="right"] [data-entry-path="资料.txt"]'), "copied entry appears in project B")
        assert (left / "资料.txt").read_text(encoding="utf-8") == (right / "资料.txt").read_text(encoding="utf-8")
        assert right_store.list_entries("", 0, 10, "+保留标签")["entries"][0]["name"] == "资料.txt"

        def invoke_menu(selector, action):
            window.evaluate(f'''document.querySelector({json.dumps(selector)}).dispatchEvent(new MouseEvent(
                'contextmenu', {{bubbles: true, cancelable: true, clientX: 240, clientY: 250}}
                )); null''')
            item = f'.file-context-menu [data-file-command="{action}"]'
            host.wait(lambda: visible(item), f"context menu action {action}")
            click(item)

        invoke_menu(right_item, "cut")
        invoke_menu('[data-pane="left"] .pane-content', "paste")
        host.wait(lambda: visible('[data-pane="left"] [data-entry-path="回执.txt"]') and not (right / "回执.txt").exists(),
                  "cut and paste moves the file into project A")
        assert (left / "回执.txt").read_text(encoding="utf-8") == "右栏"
