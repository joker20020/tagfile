import json
import sys
from uuid import uuid4

import pytest

from tagfile.app import create_app
from tagfile.workspace.registry import WorkspaceRegistry


@pytest.mark.parametrize("mode", ["brownfield", "isolation"])
@pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows WebView2")
def test_dual_pane_copies_in_both_directions_and_opens_a_bottom_panel(mode, tmp_path, windows_host):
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
    with windows_host(app, visible=True) as host:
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
        assert window.evaluate("""(() => {
            const preview = document.querySelector('.detail-preview');
            const metadata = document.querySelector('.detail-metadata');
            const tags = metadata.querySelector('.detail-tag-form');
            const fields = metadata.querySelector('.entry-field-form');
            return preview.querySelector('.file-preview') && preview.textContent.includes('归档/计划.txt')
                && preview.textContent.includes('修改日期')
                && preview.getBoundingClientRect().right <= metadata.getBoundingClientRect().left
                && tags.getBoundingClientRect().bottom <= fields.getBoundingClientRect().top
                && [preview, metadata].every(el => getComputedStyle(el).overflowY === 'auto'
                    && el.scrollWidth <= el.clientWidth + 1);
        })()""")
        interact('.entry-panel [aria-label="关闭底部面板"]')
        host.wait(lambda: not has(".entry-panel"), "dismiss the bottom panel")
        interact('.dual-toggle')
        host.wait(lambda: not has('[data-pane="right"]'), "switch back to a single file pane")


@pytest.mark.parametrize("mode", ["brownfield", "isolation"])
@pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows WebView2")
def test_file_context_menu_and_sidebar(mode, tmp_path, windows_host):
    root = tmp_path / "workspace"
    target = root / "归档"
    target.mkdir(parents=True)
    (root / "计划.txt").write_text("source", encoding="utf-8")
    device = tmp_path / "device"
    WorkspaceRegistry(device).open(root)
    app = create_app(device_dir=device)

    with windows_host(app, visible=True) as host:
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
        click('[data-slot=dialog-close]')
        host.wait(lambda: not visible('input[aria-label="新名称"]'), "close rename")
        command(original, "move")
        host.wait(lambda: visible('input[aria-label="目标文件夹"]'), "move has a destination folder input")
        click('[data-slot=dialog-close]')
        host.wait(lambda: not visible('input[aria-label="目标文件夹"]'), "close move")
        command(original, "analyze")
        host.wait(lambda: visible('[data-slot=dialog-content] [aria-label="分析范围"]'), "open AI analysis from the file")
        assert visible('.file-view') and not visible('.tool-view .ai-view')
        assert window.evaluate('document.querySelector(\'[data-slot=dialog-content] [aria-label="分析范围"]\').textContent.includes("计划.txt")')
        window.evaluate('Array.from(document.querySelectorAll("[data-slot=dialog-close]")).find(e => e.getClientRects().length).click(); null')
        host.wait(lambda: not visible('[data-slot=dialog-content] [aria-label="分析范围"]'), "close contextual analysis")
        command(original, "copy")
        host.wait(lambda: visible('[data-sonner-toast]'), "an operation toast appears")
        command(archive, "paste")
        host.wait(lambda: (target / "计划.txt").is_file(), "paste copies into the right-clicked directory")
        assert (root / "计划.txt").is_file()
        host.wait(lambda: not visible('[data-sonner-toast]'), "operation toast dismisses automatically")

        command(original, "cut")
        command(archive, "paste")
        host.wait(lambda: visible('[data-sonner-toast][data-type=error]'), "moving onto a same-name entry is reported")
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
        host.wait(lambda: visible('[data-confirm]'), "confirm recoverable deletion")
        click('[data-confirm]')
        host.wait(lambda: not (target / "计划.txt").exists(), "delete the selected file")
        assert (root / "计划.txt").is_file()
        host.wait(idle, "recycle action complete")
        click('[aria-label="更多空间操作"]')
        host.wait(lambda: window.evaluate('''(() => {
          const item = [...document.querySelectorAll("[role=menuitem]")]
            .find(node => node.textContent.trim() === "回收区" && node.getClientRects().length);
          if (!item) return false;
          item.click();
          return true;
        })()'''), "open the recycle bin")
        host.wait(lambda: window.evaluate('''(() => {
          const button = [...document.querySelectorAll("[data-slot=dialog-content] button")]
            .find(node => node.textContent.trim() === "永久删除" && node.getClientRects().length);
          if (!button) return false;
          button.click();
          return true;
        })()'''), "choose permanent deletion")
        host.wait(lambda: window.evaluate('document.querySelector("[data-confirm]")?.textContent.includes("永久删除")'),
                  "confirm permanent deletion")
        click('[data-confirm]')
        host.wait(lambda: window.evaluate('[...document.querySelectorAll("[data-slot=dialog-content]")].some(node => node.textContent.includes("回收区为空"))'),
                  "the permanently deleted record is gone")
        assert (root / "计划.txt").is_file()


@pytest.mark.parametrize("mode", ["brownfield", "isolation"])
@pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows WebView2")
def test_panes_open_different_workspaces_and_transfer_entries(mode, tmp_path, windows_host):
    left, right = tmp_path / "项目甲", tmp_path / "项目乙"
    left.mkdir()
    right.mkdir()
    (left / "资料.txt").write_text("左栏", encoding="utf-8")
    (right / "回执.txt").write_text("右栏", encoding="utf-8")
    device = tmp_path / "device"
    registry = WorkspaceRegistry(device)
    right_id = registry.open(right).id
    left_id = registry.open(left).id
    right_store = registry.store(right_id)
    left_store = registry.store(left_id)
    [entry] = left_store.list_entries("", 0, 10)["entries"]
    left_store.tag(entry["id"], "保留标签", str(uuid4()), entry["revision"])
    app = create_app(device_dir=device)

    with windows_host(app, visible=True) as host:
        window = host.windows["main"]

        def visible(selector):
            return window.evaluate(f"Boolean(document.querySelector({json.dumps(selector)})?.getClientRects().length)")

        def click(selector):
            window.evaluate(f"document.querySelector({json.dumps(selector)}).click(); null")

        def ready():
            return window.evaluate('document.querySelector(".file-view").getAttribute("aria-busy") === "false"')

        def tab(identity):
            return f'[data-pane="right"] [data-workspace-tab="{identity}"]'

        left_item = '[data-pane="left"] [data-entry-path="资料.txt"]'
        right_item = '[data-pane="right"] [data-entry-path="回执.txt"]'
        host.wait(lambda: visible(left_item) and visible('[aria-label="右栏工作空间"]'), "both workspace selectors")
        host.wait(lambda: window.evaluate('document.querySelector(".file-view").getAttribute("aria-busy") === "false"'),
                  "workspace initialization complete")
        assert not visible('[data-pane="right"] [role=combobox]')
        click('[data-pane="right"] [data-new-tab]')
        option = f'[data-open-workspace="{right_id}"]'
        host.wait(lambda: visible(option), "new workspace tab chooser")
        click(option)
        host.wait(lambda: ready() and visible(right_item), "right pane displays project B")
        assert visible(tab(left_id)) and visible(tab(right_id) + '[aria-selected=true]')
        click(tab(left_id))
        host.wait(lambda: ready() and visible(tab(left_id) + '[aria-selected=true]'), "switch back by tab")
        click(tab(right_id))
        host.wait(lambda: ready() and visible(right_item), "return to project B")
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


@pytest.mark.parametrize("mode", ["brownfield", "isolation"])
@pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows WebView2")
def test_workspace_tabs_restore_navigation_and_close_independently(mode, tmp_path, windows_host):
    first, second = tmp_path / "甲", tmp_path / "乙"
    (first / "子目录").mkdir(parents=True)
    (first / "子目录" / "笔记.txt").write_text("# 保留选择", encoding="utf-8")
    second.mkdir()
    device = tmp_path / "device"
    registry = WorkspaceRegistry(device)
    b = registry.open(second).id
    a = registry.open(first).id
    with windows_host(create_app(device_dir=device), visible=True) as host:
        window = host.windows["main"]
        left = '[data-pane="left"] '
        right = '[data-pane="right"] '
        tab_a = f'[data-workspace-tab="{a}"]'
        tab_b = f'[data-workspace-tab="{b}"]'
        folder = '[data-entry-path="子目录"]'
        file = '[data-entry-path="子目录/笔记.txt"]'

        def wait(selector):
            host.wait(lambda: window.evaluate(f"""document.querySelector('.file-view')?.getAttribute('aria-busy')
                === 'false' && !!document.querySelector({json.dumps(selector)})?.getClientRects().length"""), selector)

        def click(selector):
            wait(selector)
            window.evaluate(f"document.querySelector({json.dumps(selector)}).click(); null")

        def add(identity):
            click(left + '[data-new-tab]')
            click(f'[data-open-workspace="{identity}"]')
            wait(left + f'[data-workspace-tab="{identity}"][aria-selected=true]')

        wait(left + folder)
        window.evaluate(f"""document.querySelector({json.dumps(left + folder)})
            .dispatchEvent(new MouseEvent('dblclick', {{bubbles: true}})); null""")
        click(left + file)
        click(left + '[aria-label="条目详情"]')
        wait('.detail-preview .markdown-preview h1')
        add(b)
        wait(right + folder)
        assert window.evaluate("""(() => {
            const root = document.documentElement;
            const wasDark = root.classList.contains('dark');
            const tabs = [...document.querySelectorAll('[data-pane=left] [data-workspace-tab]')];
            try {
                return [false, true].every(dark => {
                    root.classList.toggle('dark', dark);
                    return tabs.length === 2 && tabs.every(tab => {
                        const group = tab.parentElement;
                        const label = getComputedStyle(tab);
                        const wrapper = getComputedStyle(group);
                        const line = getComputedStyle(group, '::after');
                        return label.borderTopWidth === '0px' && label.boxShadow === 'none'
                            && label.backgroundColor === 'rgba(0, 0, 0, 0)'
                            && wrapper.boxShadow === 'none' && wrapper.borderTopWidth === '0px'
                            && (tab.ariaSelected === 'true' ? line.height === '2px' : line.content === 'none');
                    });
                });
            } finally {
                root.classList.toggle('dark', wasDark);
            }
        })()"""), "workspace selection uses one underline without nested frames in either theme"
        click(left + tab_a)
        wait(left + file)
        wait('.detail-preview .markdown-preview h1')
        add(a)
        assert window.evaluate("document.querySelectorAll('[data-pane=left] [role=tab]').length") == 2
        assert json.loads(window.evaluate("localStorage.getItem('tagfile.tabs.v1.left')")) == {
            "ids": [a, b], "active": a,
        }
        click(left + tab_b + ' + button')
        wait(left + file)
        add(b)
        click(left + tab_b + ' + button')
        wait(left + file)
        click(left + tab_a + ' + button')
        wait(left + '.pane-empty')
        wait(right + tab_a + '[aria-selected=true]')
        assert json.loads(window.evaluate("localStorage.getItem('tagfile.tabs.v1.left')"))["ids"] == []
        window.reload()
        wait(left + '.pane-empty')
        wait(right + tab_a + '[aria-selected=true]')
        add(a)
        add(b)
        window.reload()
        wait(left + tab_b + '[aria-selected=true]')
        wait(left + tab_a + '[aria-selected=false]')
        wait(right + tab_a + '[aria-selected=true]')
        assert (first / "子目录" / "笔记.txt").is_file()
