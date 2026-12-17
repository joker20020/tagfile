import os
from pathlib import Path
import sys

import pytest

from serpens.__main__ import _host, load_app
from serpens.config import ProjectConfig
from serpens.ipc.authority import Authority, Peer
from serpens.plugins import prepare_plugins

from tagfile.app import create_app


PROJECT = Path(__file__).resolve().parents[2]


def test_tray_preference_persists_and_accepts_the_previous_key(tmp_path):
    path = tmp_path / "desktop-settings.json"
    app = create_app(device_dir=tmp_path)
    get = app.commands["settings.tray.get"].handler
    assert get(scope="device") == {"enabled": False}
    path.write_text('{"minimizeToTray": "false"}', encoding="utf-8")
    assert get(scope="device") == {"enabled": False}
    path.write_text('{"minimizeToTray": true}', encoding="utf-8")
    assert get(scope="device") == {"enabled": True}
    assert app.commands["settings.tray.set"].handler(scope="device", enabled=False) == {"enabled": False}
    assert create_app(device_dir=tmp_path).commands["settings.tray.get"].handler(scope="device") == {"enabled": False}


def test_menu_is_limited_to_window_lifecycle_and_tray_actions():
    config = ProjectConfig.load(PROJECT)
    assert not config.decorations and config.tray.menu_window == "tray"
    policy = Authority.load(config.authority)
    for platform in ("windows", "linux"):
        assert policy.describe(Peer("tray", platform, "app")) == {
            "serpens:window-control": {"allow": ["label"], "deny": []},
            "serpens:tray-action": {"allow": ["dismiss", "exit", "open"], "deny": []},
            "serpens:system-listen": {"allow": ["tauri://close-requested"], "deny": []},
            "serpens:window-manage": {"allow": ["prevent-close"], "deny": []},
        }
        assert not policy.allows(Peer("main", platform, "app"), "serpens:tray-action", "exit")


@pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows WebView2")
@pytest.mark.parametrize("mode", ["brownfield", "isolation"])
@pytest.mark.parametrize(("enabled", "tray_available"), [(True, True), (False, True), (True, False)])
def test_title_bar_and_custom_tray(tmp_path, monkeypatch, mode, enabled, tray_available):
    from serpens.host import win32, win32_tray
    from serpens.host.webview2_loader import resolve_loader

    if not (PROJECT / mode / "index.html").is_file():
        pytest.skip("Build the desktop assets first")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "data"))
    monkeypatch.setattr(sys, "path", list(sys.path))
    config = ProjectConfig.load(PROJECT, mode=mode)
    app = load_app(config)
    app.commands["settings.tray.set"].handler(scope="device", enabled=not enabled)
    notifications = []
    native_menus = []
    if not tray_available or not os.getenv("TAGFILE_REAL_TRAY"):
        def notify(command, _):
            notifications.append(command)
            return tray_available

        monkeypatch.setattr(win32_tray, "notify_icon", notify)
    monkeypatch.setattr(win32_tray, "create_popup_menu", lambda: native_menus.append(True))

    with prepare_plugins(config, app, platform="windows").activate(app) as plugins:
        with _host(config, app, tmp_path / "desktop", resolve_loader(), plugins, visible=True) as host:
            main, tray = host.windows["main"], host.windows["tray"]
            session = main.session

            def click(window, selector):
                window.evaluate(f"""document.querySelector('{selector}').click(); null""")

            def setting(value):
                return main.evaluate(f"""document.querySelector('.title-bar')?.dataset.trayEnabled === '{str(value).lower()}'""")

            def check_title_bar():
                # A native resize frame must not leave a strip above the WebView.
                host.wait(lambda: main.desktop.control("is-resizable", None), "resizable window")
                host.wait(lambda: main.desktop.frame_extended, "DWM frame on the restored main window")
                assert not tray.desktop.frame_extended
                assert main.desktop.bounds(True).top == main.desktop.bounds().top
                assert main.evaluate("document.querySelector('.title-bar').getBoundingClientRect().top === 0")

            def check_menu_visibility(visible):
                # A hidden WebView can still mount Vue and accept scripted clicks.
                state = "visible" if visible else "hidden"
                host.wait(lambda: bool(win32.is_visible(tray.hwnd)) == visible and
                          tray.evaluate("document.visibilityState") == state, f"tray WebView {state}", timeout=5)

            host.wait(lambda: setting(not enabled), "loaded saved preference")
            host.wait(lambda: tray.evaluate("document.querySelectorAll('.tray-menu button').length === 2"), "custom menu")
            assert not main.control("is-decorated", None) and not tray.control("is-decorated", None)
            check_title_bar()
            check_menu_visibility(False)
            assert main.tray.registered == tray_available
            assert win32.is_visible(main.hwnd) and not main.tray.hidden
            if tray_available:
                win32.send_message(main.hwnd, win32_tray.TRAY_CALLBACK, (450 << 16) | 450,
                                   win32_tray.ICON_ID << 16 | win32_tray.WM_CONTEXTMENU)
                check_menu_visibility(True)
                click(tray, ".tray-menu button:first-of-type")
                check_menu_visibility(False)
                assert main.tray.registered and not native_menus
            click(main, '[data-view="settings"]')
            host.wait(lambda: main.evaluate("Boolean(document.querySelector('#behavior [role=switch]'))"), "settings")
            click(main, '#behavior [role=switch]')
            host.wait(lambda: setting(enabled), "change takes effect without restart")
            click(main, '.title-bar [aria-label="最大化"]')
            host.wait(lambda: win32.is_maximized(main.hwnd), "maximize")
            assert not main.desktop.frame_extended
            # A correctly sized WebView can still sit in an HWND that covers the taskbar.
            work = main.desktop.control("current-monitor", None)["workArea"]
            for area in ("outer", "inner"):
                assert main.desktop.control(f"{area}-position", None) == work["position"]
                assert main.desktop.control(f"{area}-size", None) == work["size"]
            main.evaluate("""document.querySelector('.drag-area').dispatchEvent(new MouseEvent('dblclick')); null""")
            host.wait(lambda: not win32.is_maximized(main.hwnd), "double click restores")
            check_title_bar()
            click(main, '.title-bar [aria-label="最小化"]')
            host.wait(lambda: win32.is_minimized(main.hwnd), "taskbar minimize")
            assert not main.desktop.frame_extended
            assert not main.tray.hidden and win32.is_visible(main.hwnd)
            assert main.tray.registered == tray_available
            main.control("unminimize", None)
            def change_language(label, expected):
                main.evaluate("""document.querySelector('[data-language]')
                    .dispatchEvent(new KeyboardEvent('keydown', {key:'Enter', bubbles:true})); null""")
                host.wait(lambda: main.evaluate("!!document.querySelector('[role=option]')"), "language options")
                main.evaluate(f"""[...document.querySelectorAll('[role=option]')]
                    .find(o=>o.textContent.trim()==='{label}').click(); null""")
                host.wait(lambda: tray.evaluate(f"document.querySelector('.tray-menu')?.textContent.includes('{expected}')"),
                          "tray language follows main window")
                host.wait(lambda: main.evaluate("!document.querySelector('[role=option]')"), "language menu closed")

            change_language("English", "Quit Tagfile")
            change_language("简体中文", "退出 Tagfile")
            click(main, '[data-preset="paper"]')
            host.wait(lambda: tray.evaluate('document.documentElement.dataset.palette === "paper"'), "tray uses preset")
            main.evaluate("""(() => {
              const picker = document.querySelector('input[aria-label="强调色"]');
              picker.value = '#753ba8';
              picker.dispatchEvent(new Event('input', {bubbles: true}));
            })(); null""")
            host.wait(lambda: tray.evaluate('document.documentElement.dataset.palette === "custom"'), "tray uses custom color")
            click(main, '[data-preset="mint"]')
            click(main, '[data-preset="custom"]')
            assert main.evaluate("""document.querySelector('input[aria-label="强调色"]').value === '#753ba8'""")
            click(main, '[aria-label="紧凑布局"]')
            host.wait(lambda: tray.evaluate('document.documentElement.classList.contains("compact")'), "tray density")
            click(main, '.settings-page input[value="dark"]')
            host.wait(lambda: tray.evaluate('document.documentElement.classList.contains("dark")'), "dark tray theme")
            click(main, '.settings-page input[value="light"]')
            host.wait(lambda: tray.evaluate('!document.documentElement.classList.contains("dark")'), "light tray theme")
            click(main, '.title-bar .close')
            if not enabled:
                host.wait(lambda: not main.alive, "close exits with tray disabled")
                assert not main.tray.registered
                return

            if not tray_available:
                host.wait(lambda: notifications.count(win32_tray.NIM_ADD) >= 2, "registration retried on close")
                assert not main.tray.hidden and win32.is_visible(main.hwnd)
                assert main.alive and not host.quit_requested.is_set()
                return

            host.wait(lambda: main.tray.hidden, "close to tray")
            assert not win32.is_visible(main.hwnd)
            assert main.alive and not host.quit_requested.is_set()

            def right_click():
                win32.send_message(main.hwnd, win32_tray.TRAY_CALLBACK, (450 << 16) | 450,
                                   win32_tray.ICON_ID << 16 | win32_tray.WM_CONTEXTMENU)
                check_menu_visibility(True)
                assert not native_menus
                assert tray.evaluate("document.body.scrollHeight <= innerHeight")

            right_click()
            tray.evaluate("window.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape'})); null")
            check_menu_visibility(False)
            assert main.tray.hidden
            right_click()
            win32.send_message(tray.hwnd, 0x0010, 0, 0)
            check_menu_visibility(False)
            assert tray.alive and main.tray.hidden
            right_click()
            click(tray, ".tray-menu button:first-of-type")
            host.wait(lambda: not main.tray.hidden and win32.is_visible(main.hwnd), "restore original window")
            check_menu_visibility(False)
            assert main.session is session
            assert main.tray.registered
            click(main, '.title-bar [aria-label="最小化"]')
            host.wait(lambda: win32.is_minimized(main.hwnd), "minimized before taskbar close")
            win32.send_message(main.hwnd, 0x0010, 0, 0)  # WM_CLOSE / Alt+F4
            host.wait(lambda: main.tray.hidden, "system close also goes to tray")
            win32.send_message(main.hwnd, win32_tray.TRAY_CALLBACK, 0,
                               win32_tray.ICON_ID << 16 | win32_tray.NIN_SELECT)
            host.wait(lambda: win32.is_visible(main.hwnd) and not win32.is_minimized(main.hwnd),
                      "single tray click restores from taskbar close")
            click(main, '.title-bar .close')
            host.wait(lambda: main.tray.hidden, "close to tray again")
            right_click()
            click(tray, ".tray-menu button:last-of-type")
            host.wait(host.quit_requested.is_set, "explicit quit")
        assert not main.alive
