import json
import sys
from uuid import uuid4

import pytest

from tagfile.app import create_app
from tagfile.workspace.registry import WorkspaceRegistry


@pytest.mark.parametrize("mode", ["brownfield", "isolation"])
@pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows WebView2")
def test_external_browse_field_preview_and_geo_tag_in_the_desktop(mode, tmp_path, windows_host, monkeypatch):
    folder = tmp_path / "space"
    external = tmp_path / "archive"
    folder.mkdir()
    (external / "trip").mkdir(parents=True)
    (external / "trip" / "外部记录.txt").write_text("外部目录可在应用内探索", encoding="utf-8")
    (folder / "photos.txt").write_text("山景", encoding="utf-8")
    device = tmp_path / "device"
    registry = WorkspaceRegistry(device)
    store = registry.store(registry.open(folder).id)
    store.catalog.define_field({"name": "评分", "type": "text"})
    [entry] = store.list_entries("", 0, 10)["entries"]
    store.field(entry["id"], "评分", "17", str(uuid4()), entry["revision"])
    (folder / "top[Work].txt").touch()
    (folder / "sub").mkdir()
    (folder / "sub" / "nested[Work].txt").touch()
    store.links.add(external, "", str(uuid4()))
    opened = []
    monkeypatch.setattr("tagfile.workspace.links.open_default", opened.append)
    app = create_app(device_dir=device)
    with windows_host(app, visible=False) as host:
        window = host.windows["main"]

        def click(selector, label, event="click"):
            script = fr"""(() => {{
              const item = [...document.querySelectorAll({json.dumps(selector)})]
                .find(node => node.getClientRects().length && node.textContent.trim().replace(/\s+/g, ' ').startsWith({json.dumps(label)}));
              if (!item || item.disabled) return false;
              if ({json.dumps(event)} === "click") item.click();
              else item.dispatchEvent(new MouseEvent({json.dumps(event)}, {{ bubbles: true }}));
              return true;
            }})()"""
            host.wait(lambda: window.evaluate(script), f"click {label}")

        def inspect():
            window.evaluate('document.querySelector(\'[data-pane="left"] [aria-label="条目详情"]\').click(); null')

        def close_inspector():
            window.evaluate('document.querySelector(\'.entry-panel [aria-label="关闭底部面板"]\').click(); null')

        def choose_option(control, label):
            host.wait(lambda: window.evaluate(f'Boolean(document.querySelector(\'[role="combobox"][aria-label="{control}"]\'))'),
                      f"select {control}")
            window.evaluate(f'''document.querySelector('[role="combobox"][aria-label="{control}"]')
                                .dispatchEvent(new KeyboardEvent('keydown', {{key:'Enter', bubbles:true}})); null''')
            click('[role=option]', label)

        click('[data-pane="left"] .entry-button', "archive.taglink", "dblclick")
        click('[data-pane="left"] .entry-button[data-entry-path="archive.taglink/trip"]', "trip", "dblclick")
        host.wait(lambda: window.evaluate('document.querySelector(\'[data-pane="left"] .pane-breadcrumb\')?.textContent.includes("trip")'),
                  "linked directory is shown as a relative breadcrumb in the file pane")
        assert not window.evaluate('Boolean(document.querySelector(".entry-panel"))')
        click('[data-pane="left"] .entry-button[data-entry-path="archive.taglink/trip/外部记录.txt"]', "外部记录.txt", "dblclick")
        host.wait(lambda: opened == [external / "trip" / "外部记录.txt"], "double-click opens the original file")
        assert not (folder / "archive").exists()
        click('[data-pane="left"] .pane-breadcrumb button', "space")
        click('[data-pane="left"] .entry-button', "photos.txt")
        inspect()

        def original_status_response():
            requests = {row["id"] for row in host.trace if row["stage"] == "handler" and row["operation"] == "links.original"}
            return next((row["operation"] for row in host.trace
                         if row["stage"] == "queued_for_page" and row["id"] in requests), None)

        host.wait(original_status_response, "original status for a regular file")
        assert original_status_response() == "result"
        click('[data-pane="left"] .entry-button', "archive.taglink", "dblclick")
        host.wait(lambda: window.evaluate('document.querySelector(\'[data-pane="left"] .pane-breadcrumb\')?.textContent.includes("archive")'),
                  "double-click navigates while the detail panel is open")
        assert window.evaluate('Boolean(document.querySelector(".entry-panel"))')
        click('[data-pane="left"] .pane-breadcrumb button', "space")
        click('[data-pane="left"] .entry-button', "photos.txt")
        close_inspector()
        click(".catalog-toggle", "标签库")
        click('[aria-label="标签库"] [role="tab"]', "目录标签", "mousedown")
        host.wait(lambda: window.evaluate('document.querySelector(".directory-tag")?.textContent.includes("1")'),
                  "tag count for current folder")
        click(".directory-tag", "Work")
        host.wait(lambda: window.evaluate("""document.querySelectorAll('[data-pane="left"] .entry-button').length === 1
            && !!document.querySelector('[data-pane="left"] [data-entry-path="top[Work].txt"]')"""),
                  "filter stays within current folder")
        click(".directory-recursive [role=checkbox]", "")
        host.wait(lambda: window.evaluate("""document.querySelector(".directory-tag")?.textContent.includes("2")
            && !!document.querySelector('[data-pane="left"] [data-entry-path="sub/nested[Work].txt"]')"""),
                  "include descendants in both count and filter")
        click(".directory-tag", "Work")
        click('[data-pane="left"] .entry-button', "photos.txt")
        tagspaces = folder / ".ts"
        tagspaces.mkdir(exist_ok=True)
        (tagspaces / "tsl.json").write_text(json.dumps({"tagGroups": [{
            "uuid": str(uuid4()), "title": "本地分组", "children": [{"title": "本地标签"}],
        }]}, ensure_ascii=False), encoding="utf-8")
        click('[aria-label="标签库"] [role="tab"]', "字段与设置", "mousedown")
        click('[aria-label="标签库"] [data-slot=accordion-trigger]', "导入与导出")
        click('.import-folder-groups', "导入当前目录")
        host.wait(lambda: any(group["title"] == "本地分组" for group in store.catalog.read()["groups"]),
                  "import TagSpaces groups independently of tag usage")
        click('[aria-label="标签库"] [data-slot=accordion-trigger]', "自定义字段定义")
        click('[aria-label="标签库"] button', "评分")
        choose_option('字段类型', '数字')
        click('[aria-label="标签库"] button', "预览字段变更")
        host.wait(lambda: window.evaluate(r'document.querySelector(".field-review")?.textContent.replace(/\s+/g, " ").includes("转换为 17")'),
                  "field conversion preview")
        [previewed] = store.list_entries("", 0, 10, "photos.txt")["entries"]
        assert previewed["fields"]["评分"] == "17"
        click('[aria-label="字段变更预览"] button', "确认字段迁移")
        host.wait(lambda: window.evaluate('document.querySelector(".field-review")?.textContent.includes("字段已保存")'),
                  "field conversion applied")
        [committed] = store.list_entries("", 0, 10, "photos.txt")["entries"]
        assert committed["fields"]["评分"] == 17
        click('[aria-label="标签库"] [role="tab"]', "智能标签", "mousedown")
        choose_option('智能标签类型', '地理坐标')
        host.wait(lambda: window.evaluate('Boolean(document.querySelector(".geo-map svg"))'), "offline map")
        window.evaluate("""(() => {
          const map = document.querySelector('.geo-map');
          map.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }));
          return true;
        })()""")
        click(".geo-picker button", "应用到所选条目")
        host.wait(lambda: bool(store.list_entries("", 0, 10, "photos.txt")["entries"][0]["tags"]),
                  "Plus Code tag applied to selected note")


@pytest.mark.parametrize("mode", ["brownfield", "isolation"])
@pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows WebView2")
def test_desktop_shell_adapts_and_keeps_tool_views_accessible(mode, tmp_path, windows_host):
    import ctypes as c
    from ctypes import wintypes as w

    from serpens.host.win32 import api, user, window_dpi
    folder = tmp_path / "资料"
    folder.mkdir()
    (folder / "项目笔记.txt").write_text("任务记录", encoding="utf-8")
    device = tmp_path / "device"
    WorkspaceRegistry(device).open(folder)
    app = create_app(device_dir=device)
    resize = api(user, "SetWindowPos", w.BOOL, w.HWND, w.HWND, c.c_int, c.c_int, c.c_int, c.c_int, w.UINT)
    with windows_host(app, visible=True) as host:
        main = host.windows["main"]
        scale = window_dpi(main.hwnd) / 96

        def click(selector):
            main.evaluate(f"document.querySelector({json.dumps(selector)}).click(); null")

        def visible(selector):
            return main.evaluate(f"Boolean(document.querySelector({json.dumps(selector)})?.getClientRects().length)")

        def title_positions():
            return main.evaluate("""['.sidebar-toggle', '.drag-area img'].map(selector => {
                const {x, y} = document.querySelector(selector).getBoundingClientRect();
                return [x, y];
            })""")

        def check_title_bar():
            host.wait(lambda: main.evaluate("""(() => {
                const bar = document.querySelector('.title-bar');
                const bounds = el => el.getBoundingClientRect();
                const search = bounds(bar.querySelector('.global-search input'));
                const toggle = bounds(bar.querySelector('.sidebar-toggle'));
                const logo = bounds(bar.querySelector('.drag-area img'));
                const icon = bounds(document.querySelector('#main-navigation [data-view=files] svg'));
                const collapsed = bar.querySelector('.sidebar-toggle').ariaExpanded === 'false';
                const center = rect => rect.left + rect.width / 2;
                const aligned = !collapsed || Math.abs(center(toggle) - center(icon)) <= 1;
                const buttons = [...bar.querySelectorAll(':scope > button:not(.sidebar-toggle)')];
                return bounds(bar).height === 36 && search.top >= 3 && search.bottom <= bounds(bar).bottom - 3
                    && aligned && toggle.right < logo.left && logo.right < search.left && search.right < bounds(buttons[0]).left
                    && document.elementFromPoint(center(toggle), toggle.top + toggle.height / 2)?.closest('.sidebar-toggle')
                    && buttons.length === 3 && buttons.every(button => {
                        const rect = bounds(button);
                        return rect.width >= 44 && rect.height >= 32 &&
                            document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2)
                                ?.closest('button') === button;
                    });
            })()"""), "title bar fits and all window buttons are clickable after resize")
            assert title_positions() == initial_positions

        host.wait(lambda: visible('.entry-button'), "file browser mounted")
        assert resize(main.hwnd, None, 0, 0, round(1260 * scale), round(810 * scale), 0x0006)
        host.wait(lambda: main.evaluate('innerWidth > 1090'), "wide WebView viewport")
        host.wait(lambda: visible('.app-shell:not(.collapsed)'), "wide navigation after media query update", timeout=5)
        initial_positions = title_positions()
        check_title_bar()
        click('.sidebar-toggle')
        host.wait(lambda: visible('.app-shell.collapsed'), "collapse navigation")
        check_title_bar()
        click('.sidebar-toggle')
        host.wait(lambda: visible('.app-shell:not(.collapsed)'), "restore navigation")
        check_title_bar()
        assert visible('[data-pane="left"]') and visible('[data-pane="right"]')
        for route, panel in (('devices', '.sync-view'), ('ai', '.ai-view'), ('jobs', '.job-panel'),
                             ('workspaces', '[aria-label="工作空间管理"]'), ('settings', '.settings-page')):
            click(f'[data-view="{route}"]')
            host.wait(lambda: visible(panel), f"tool view {panel}")
            assert not visible('.file-view')
        click('.settings-page input[value="light"]')
        host.wait(lambda: main.evaluate('localStorage.getItem("tagfile-theme") === "light"'), "explicit light theme")
        click('.settings-page input[value="dark"]')
        host.wait(lambda: main.evaluate('document.documentElement.classList.contains("dark")'), "dark settings theme")
        click('.settings-page input[value="system"]')
        host.wait(lambda: main.evaluate('localStorage.getItem("tagfile-theme") === "system"'), "system theme saved")
        assert main.evaluate('document.documentElement.classList.contains("dark") === matchMedia("(prefers-color-scheme: dark)").matches')
        click('.settings-page input[value="light"]')
        main.evaluate("window.dispatchEvent(new KeyboardEvent('keydown', {key: 'f', ctrlKey: true})); null")
        host.wait(lambda: main.evaluate('document.activeElement?.id === "file-search-left"'), "search keyboard shortcut")
        assert visible('.file-view')

        assert resize(main.hwnd, None, 0, 0, round(400 * scale), round(700 * scale), 0x0006)
        host.wait(lambda: main.evaluate('innerWidth < 510'), "narrow WebView viewport")
        check_title_bar()
        click('.sidebar-toggle')
        host.wait(lambda: visible('.app-shell.collapsed'), "collapse narrow navigation")
        check_title_bar()
        host.wait(lambda: main.evaluate("document.querySelector('.global-search input').placeholder === '搜索文件'"),
                  "short search hint in narrow windows")
        click('[aria-label="切换为深色外观"]')
        host.wait(lambda: main.evaluate('document.documentElement.classList.contains("dark")'), "dark appearance")
        click('.dual-toggle')
        host.wait(lambda: not visible('[data-pane="right"]'), "narrow single pane")
        click('button[aria-label="网格"]')
        host.wait(lambda: visible('.pane-grid'), "narrow file grid")
        dimensions = '''Array.from(document.querySelectorAll('.app-header, .file-view, .file-pane'))
                         .map(element => [element.className, element.scrollWidth, element.clientWidth])'''
        try:
            host.wait(lambda: all(scroll <= width + 1 for _, scroll, width in main.evaluate(dimensions)),
                      "narrow file layout settles without horizontal overflow")
        except TimeoutError:
            pytest.fail(f"Horizontal overflow after resize: {main.evaluate(dimensions)}")
        click('[data-view="workspaces"]')
        host.wait(lambda: visible('.workspace-settings-row'), "registered workspace displayed")
        assert main.evaluate("""(() => {
            const row = document.querySelector('.workspace-settings-row');
            return row.querySelector('svg').getBoundingClientRect().left - row.getBoundingClientRect().left >= 16;
        })()""")
        click('[aria-label="从列表移除 资料"]')
        host.wait(lambda: visible('.confirmation'), "remove workspace confirmation")
        click('[data-confirm]')
        host.wait(lambda: not visible('.workspace-settings-row'), "workspace removed from registry view")
        assert (folder / "项目笔记.txt").read_text(encoding="utf-8") == "任务记录"


@pytest.mark.parametrize("mode", ["brownfield", "isolation"])
@pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows WebView2")
def test_virtual_files_grid_and_compact_rows(mode, tmp_path, windows_host):
    from PIL import Image

    folder = tmp_path / "photos"
    folder.mkdir()
    Image.new("RGB", (600, 400), "blue").save(folder / "00.png")
    for number in range(1, 98):
        (folder / f"{number:02}.txt").write_text(str(number))
    device = tmp_path / "device"
    WorkspaceRegistry(device).open(folder)
    with windows_host(create_app(device_dir=device), visible=True) as host:
        main = host.windows["main"]

        def wait(expression):
            host.wait(lambda: main.evaluate(expression), expression)

        wait("!!document.querySelector('[data-pane=left] .file-glyph img')?.naturalWidth")
        assert main.evaluate("document.querySelectorAll('[data-pane=left] .entry-button').length < 98")
        main.evaluate("document.querySelector('[data-pane=left] .entries').scrollTop = 5000; null")
        wait("""!!document.querySelector('[data-pane=left] [data-entry-path="97.txt"]')""")
        main.evaluate("document.querySelector('[data-view=settings]').click(); null")
        wait("""!!document.querySelector('[aria-label="紧凑布局"]')""")
        main.evaluate("""document.querySelector('[aria-label="紧凑布局"]').click(); null""")
        main.evaluate("document.querySelector('[data-view=files]').click(); null")
        wait("document.querySelector('.pane-list .file-entry')?.offsetHeight === 31")
        main.evaluate("""document.querySelector('button[aria-label="网格"]').click(); null""")
        wait("document.querySelectorAll('[data-pane=left] .pane-grid .entry-button').length === 98")
        assert main.evaluate("localStorage.getItem('tagfile-layout') === 'grid'")
        assert main.evaluate("JSON.parse(localStorage.getItem('tagfile.appearance.v1')).compact")
