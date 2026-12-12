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
def test_dual_pane_copies_in_both_directions_and_opens_a_bottom_drawer(mode, tmp_path):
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
        host.wait(lambda: window.evaluate('document.querySelector(".el-drawer.btt")?.textContent.includes("跟进")'),
                  "details drawn from the bottom")
        assert window.evaluate('!document.querySelector(".el-drawer.rtl[aria-label=条目详情]")')
        interact('.el-drawer.btt .el-drawer__close-btn')
        host.wait(lambda: not window.evaluate('Boolean(document.querySelector(".el-drawer.btt")?.getClientRects().length)'),
                  "dismiss the details drawer")
        interact('.dual-toggle')
        host.wait(lambda: not has('[data-pane="right"]'), "switch back to a single file pane")
