import json
import os
from pathlib import Path
import sys

import pytest
from serpens.config import ProjectConfig

from tagfile.app import create_app


@pytest.mark.skipif(sys.platform != "win32", reason="Requires the Windows Shell")
def test_native_folder_dialog_can_be_cancelled():
    import ctypes as c
    from ctypes import wintypes as w
    from threading import Event, Thread
    from time import monotonic, sleep

    from tagfile.platform.windows import choose_folder

    if not os.environ.get("SERPENS_WEBVIEW2_LOADER"):
        pytest.skip("Set SERPENS_WEBVIEW2_LOADER for native desktop tests")
    user = c.WinDLL("user32")
    user.FindWindowW.argtypes = (w.LPCWSTR, w.LPCWSTR)
    user.FindWindowW.restype = w.HWND
    user.GetWindowThreadProcessId.argtypes = (w.HWND, c.POINTER(w.DWORD))
    user.PostMessageW.argtypes = (w.HWND, w.UINT, w.WPARAM, w.LPARAM)
    done = Event()
    result = []

    def show():
        try:
            result.append(choose_folder())
        except Exception as error:
            result.append(error)
        finally:
            done.set()

    Thread(target=show, daemon=True).start()
    deadline = monotonic() + 10
    while not done.is_set() and monotonic() < deadline:
        window = user.FindWindowW("#32770", "选择 Tagfile 工作空间")
        if window:
            owner = w.DWORD()
            user.GetWindowThreadProcessId(window, c.byref(owner))
            if owner.value == os.getpid():
                assert user.PostMessageW(window, 0x0010, 0, 0)  # WM_CLOSE
                break
        sleep(0.05)
    assert done.wait(5), "Native folder dialog did not close"
    assert result == [None]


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
    app._bind_desktop(ProjectConfig.load(root, mode=mode))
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
