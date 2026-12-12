import json
import os
from pathlib import Path
import sys

import pytest

from tagfile.app import create_app


@pytest.mark.parametrize("mode", ["brownfield", "isolation"])
@pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows WebView2")
def test_vue_folder_selection_and_reload(mode, tmp_path):
    from serpens.host.windows import WindowsApp

    loader = os.environ.get("SERPENS_WEBVIEW2_LOADER")
    if not loader:
        pytest.skip("Set SERPENS_WEBVIEW2_LOADER for real WebView2 tests")
    root = Path(__file__).resolve().parents[2]
    folder = tmp_path / "照片 2026"
    folder.mkdir()
    (folder / "same.txt").write_text("Vue + Serpens", encoding="utf-8")
    choices = iter([folder, None])
    app = create_app(pick_folder=lambda: next(choices), device_dir=tmp_path / "device")
    with WindowsApp(Path(loader), root, tmp_path / "webview", mode,
                    commands=app.commands, topics=app.topics, visible=False) as host:
        assert host.engine_version
        main = host.windows["main"]
        button = 'document.querySelector("#choose-folder")'
        host.wait(lambda: main.evaluate(f"Boolean({button} && !{button}.disabled)"), "Vue startup")
        expected = json.dumps(str(folder))
        main.evaluate(f"{button}.click(); null")
        host.wait(lambda: main.evaluate(f'document.querySelector("#active-folder")?.textContent === {expected}'),
                  "chosen folder displayed")
        host.wait(lambda: main.evaluate(f"!{button}.disabled"), "folder listing loaded")
        assert main.evaluate('document.querySelector(".entries").textContent.includes("same.txt")')
        main.evaluate(f"{button}.click(); null")
        host.wait(lambda: main.evaluate(f"!{button}.disabled"), "picker cancellation")
        assert main.evaluate(f'document.querySelector("#active-folder").textContent === {expected}')
        main.reload()
        host.wait(lambda: main.evaluate(f'document.querySelector("#active-folder")?.textContent === {expected}'),
                  "workspace restored after WebView reload")
