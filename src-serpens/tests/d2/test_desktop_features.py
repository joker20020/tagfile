import json
import os
from pathlib import Path
import sys
from uuid import uuid4

import pytest

from tagfile.app import create_app
from tagfile.workspace.registry import WorkspaceRegistry


@pytest.mark.parametrize("mode", ["brownfield", "isolation"])
@pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows WebView2")
def test_external_browse_field_preview_and_geo_tag_in_the_desktop(mode, tmp_path):
    from serpens.host.windows import WindowsApp

    loader = os.environ.get("SERPENS_WEBVIEW2_LOADER")
    if not loader:
        pytest.skip("Set SERPENS_WEBVIEW2_LOADER for real WebView2 tests")
    project = Path(__file__).resolve().parents[2]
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
    store.links.add(external, "", str(uuid4()))
    app = create_app(device_dir=device)
    with WindowsApp(Path(loader), project, tmp_path / "webview", mode,
                    commands=app.commands, topics=app.topics, visible=False) as host:
        window = host.windows["main"]

        def click(selector, label):
            script = fr"""(() => {{
              const item = [...document.querySelectorAll({json.dumps(selector)})]
                .find(node => node.textContent.trim().replace(/\s+/g, ' ').startsWith({json.dumps(label)}));
              if (!item || item.disabled) return false;
              item.click(); return true;
            }})()"""
            host.wait(lambda: window.evaluate(script), f"click {label}")

        click(".entries button", "archive.taglink")
        click("button", "展开外部目录")
        click('[aria-label="外部目录内容"] button', "trip/")
        click('[aria-label="外部目录内容"] button', "外部记录.txt")
        host.wait(lambda: window.evaluate('document.querySelector("pre")?.textContent.includes("应用内探索")'),
                  "external file preview")
        window.evaluate('document.querySelector(\'[aria-label="关闭条目详情"]\').click(); null')
        click(".entries button", "photos.txt")
        click(".catalog-toggle", "标签库")
        click('[aria-label="标签库"] button', "管理")
        click('[aria-label="标签库"] summary', "自定义字段定义")
        click('[aria-label="标签库"] button', "评分")
        window.evaluate("""(() => {
          const field = document.querySelector('[aria-label="字段类型"]');
          field.value = 'number';
          field.dispatchEvent(new Event('change', { bubbles: true }));
          return true;
        })()""")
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
        click('[aria-label="标签库"] summary', "智能标签")
        window.evaluate("""(() => {
          const picker = document.querySelector('[aria-label="智能标签类型"]');
          picker.value = 'geo';
          picker.dispatchEvent(new Event('change', { bubbles: true }));
          return true;
        })()""")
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
def test_desktop_shell_adapts_and_keeps_tool_views_accessible(mode, tmp_path):
    import ctypes as c
    from ctypes import wintypes as w

    from serpens.host.win32 import api, user
    from serpens.host.windows import WindowsApp

    loader = os.environ.get("SERPENS_WEBVIEW2_LOADER")
    if not loader:
        pytest.skip("Set SERPENS_WEBVIEW2_LOADER for real WebView2 tests")
    project = Path(__file__).resolve().parents[2]
    folder = tmp_path / "资料"
    folder.mkdir()
    (folder / "项目笔记.txt").write_text("任务记录", encoding="utf-8")
    device = tmp_path / "device"
    WorkspaceRegistry(device).open(folder)
    app = create_app(device_dir=device)
    resize = api(user, "SetWindowPos", w.BOOL, w.HWND, w.HWND, c.c_int, c.c_int, c.c_int, c.c_int, w.UINT)
    with WindowsApp(Path(loader), project, tmp_path / "webview", mode,
                    commands=app.commands, topics=app.topics, visible=True) as host:
        main = host.windows["main"]

        def click(selector):
            main.evaluate(f"document.querySelector({json.dumps(selector)}).click(); null")

        def visible(selector):
            return main.evaluate(f"Boolean(document.querySelector({json.dumps(selector)})?.getClientRects().length)")

        host.wait(lambda: visible('.entry-name'), "file browser mounted")
        assert resize(main.hwnd, None, 0, 0, 1260, 810, 0x0006)
        host.wait(lambda: main.evaluate('innerWidth > 1090'), "wide WebView viewport")
        assert visible('.sidebar')
        assert main.evaluate('''const side = document.querySelector('.sidebar-body'); side.scrollWidth <= side.clientWidth + 1''')
        click('.entry-button')
        host.wait(lambda: visible('.details'), "wide inspector")
        assert main.evaluate('document.querySelector(".browser").getBoundingClientRect().right <= document.querySelector(".details").getBoundingClientRect().left')

        for position, panel in ((3, '.sync-view'), (4, '.ai-view'), (5, '.job-panel')):
            click(f'.primary-nav button:nth-child({position})')
            host.wait(lambda: visible(panel), f"tool view {panel}")
            assert not visible('.browser')
        main.evaluate("window.dispatchEvent(new KeyboardEvent('keydown', {key: 'f', ctrlKey: true})); null")
        host.wait(lambda: main.evaluate('document.activeElement?.id === "file-search"'), "search keyboard shortcut")
        assert visible('.details')

        assert resize(main.hwnd, None, 0, 0, 400, 700, 0x0006)
        host.wait(lambda: main.evaluate('innerWidth < 510'), "narrow WebView viewport")
        assert visible('.mobile-menu') and not visible('.sidebar') and visible('.drawer-shade')
        click('.mobile-menu')
        host.wait(lambda: visible('.sidebar.is-open'), "navigation drawer")
        assert main.evaluate('document.querySelector(".stage").inert')
        click('.sidebar-footer button')
        host.wait(lambda: main.evaluate('document.documentElement.dataset.theme === "dark"'), "dark appearance")
        click('.sidebar-close')
        host.wait(lambda: not visible('.sidebar'), "navigation drawer closed")
        assert main.evaluate('document.activeElement?.classList.contains("mobile-menu")')
        click('.drawer-heading [aria-label="关闭条目详情"]')
        click('[aria-label="网格视图"]')
        host.wait(lambda: visible('.entries.grid'), "narrow file grid")
        assert main.evaluate('''Array.from(document.querySelectorAll('.topbar, .browser, .file-surface'))
                                .every(element => element.scrollWidth <= element.clientWidth + 1)''')
