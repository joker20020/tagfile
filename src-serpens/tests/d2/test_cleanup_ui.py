import json
import os
import sys
from time import time

import pytest

from tagfile.app import create_app
from tagfile.workspace.registry import WorkspaceRegistry


@pytest.mark.parametrize("mode", ["brownfield", "isolation"])
@pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows WebView2")
def test_cleanup_preview_and_explicit_permanent_confirmation(mode, tmp_path, windows_host):
    profile, root = tmp_path / "profile", tmp_path / "space"
    cache = root / "cache"
    cache.mkdir(parents=True)
    old = cache / "old.tmp"
    old.write_bytes(b"sample")
    os.utime(old, (time() - 864000, time() - 864000))
    (cache / "fresh.tmp").touch()
    other = root / "outside.tmp"
    other.touch()
    os.utime(other, (time() - 864000, time() - 864000))
    registry = WorkspaceRegistry(profile)
    registry.open(root)
    app = create_app(device_dir=profile, pick_folder=lambda: cache)
    with windows_host(app, visible=False) as host:
        window = host.windows["main"]

        def wait(expression):
            host.wait(lambda: window.evaluate(expression), expression)

        def click(selector):
            button = f"document.querySelector({json.dumps(selector)})"
            wait(f"!!{button} && !{button}.disabled")
            window.evaluate(f"{button}.click(); null")

        click('[data-view="workspaces"]')
        click(".workspace-cleanup")
        click('[data-template="cleanTemp"]')
        wait("document.querySelector('.clean-permanent [role=checkbox]')?.ariaChecked === 'false'")
        click(".clean-pick")
        wait("!!document.querySelector('.cleanup-dialog [title=cache]')")
        click(".clean-permanent [role=checkbox]")
        click(".clean-save")
        click("[data-confirm]")
        click(".clean-scan")
        wait("document.querySelectorAll('.clean-item').length === 1")
        assert window.evaluate("document.querySelector('.clean-item').textContent.includes('cache/old.tmp')")
        assert old.is_file()
        click(".clean-item [role=checkbox]")
        click(".clean-apply")
        wait("document.querySelector('.confirmation')?.textContent.includes('1 个将永久删除') === true")
        assert old.is_file()
        click("[data-confirm]")
        wait("document.querySelector('.cleanup-dialog')?.textContent.includes('永久删除 1 项') === true")
        assert not old.exists() and other.is_file() and (cache / "fresh.tmp").is_file()
        click('[data-slot=dialog-close]')
        click(".workspace-cleanup")
        wait("document.querySelector('.cleanup-dialog')?.textContent.includes('临时文件') === true")


@pytest.mark.parametrize("mode", ["brownfield", "isolation"])
@pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows WebView2")
def test_preset_and_yaml_report_preview(mode, tmp_path, windows_host):
    import ctypes as c
    from ctypes import wintypes as w

    from serpens.host.win32 import api, user, window_dpi

    profile, root = tmp_path / "profile", tmp_path / "space"
    (root / "logs").mkdir(parents=True)
    log = root / "logs/example.log"
    log.write_bytes(b"log")
    stamp = time() - 45 * 86400
    os.utime(log, (stamp, stamp))
    (root / "VMs").mkdir()
    disk = root / "VMs/disk.vhdx"
    disk.write_bytes(b"disk")
    WorkspaceRegistry(profile).open(root)
    with windows_host(create_app(device_dir=profile), visible=True) as host:
        window = host.windows["main"]

        def wait(expression):
            host.wait(lambda: window.evaluate(expression), expression)

        def click(selector):
            button = f"document.querySelector({json.dumps(selector)})"
            wait(f"!!{button} && !{button}.disabled")
            window.evaluate(f"{button}.click(); null")

        def tab(selector):
            button = f"document.querySelector({json.dumps(selector)})"
            wait(f"!!{button}")
            window.evaluate(f"{button}.dispatchEvent(new MouseEvent('mousedown',{{bubbles:true}})); null")
            wait(f"{button}.ariaSelected === 'true'")
            assert window.evaluate("""[...document.querySelectorAll('.cleanup-dialog [role=tabpanel]')]
                                      .filter(el => el.offsetHeight > 0).length === 1""")

        def layout():
            return window.evaluate("""['[data-slot=dialog-content]', '.cr-library', '.cr-editor'].map(s => {
              const {x,y,width,height} = document.querySelector(s).getBoundingClientRect();
              return [x,y,width,height].map(Math.round)
            })""")

        def resize(width, height):
            scale = window_dpi(window.hwnd) / 96
            position = api(user, "SetWindowPos", w.BOOL, w.HWND, w.HWND, c.c_int, c.c_int, c.c_int, c.c_int, w.UINT)
            assert position(window.hwnd, None, 0, 0, round(width * scale), round(height * scale), 0x0006)
            wait(f"Math.abs(innerWidth - {width}) < 24")

        resize(1060, 780)
        click('[data-view="workspaces"]')
        click(".workspace-cleanup")
        tab(".cr-library")
        click('[data-clean-id="system.logs"] button')
        wait("!!document.querySelector('.clean-permanent')")
        tab(".cr-library")
        # Measure tab changes at the final scale, independently of the initial opening zoom.
        window.evaluate("document.querySelector('[data-slot=dialog-content]').getAnimations().forEach(a => a.finish()); null")
        window.evaluate("""const search = document.querySelector('.cr-panel input:not([type=file])');
          search.value = '.'; search.dispatchEvent(new Event('input',{bubbles:true}));
          document.querySelector('.cr-scroll').scrollTop = 80; null""")
        wait("document.querySelector('.cr-scroll').scrollTop === 80")
        original = layout()
        tab(".cr-editor")
        assert layout() == original
        assert window.evaluate("""document.querySelector('.cr-text').getBoundingClientRect().right <=
                                  document.querySelector('.cr-split .cr-list').getBoundingClientRect().left"""), (
            original, window.evaluate("getComputedStyle(document.querySelector('.cr-split')).gridTemplateColumns"))
        yaml = """- id: custom.disks
  name: Disk usage
  risk: L0
  category: dev
  targets:
    - paths: [VMs]
"""
        window.evaluate(f"document.querySelector('.cr-text').value = {json.dumps(yaml)};"
                        "document.querySelector('.cr-text').dispatchEvent(new Event('input',{bubbles:true})); null")
        tab(".cr-library")
        assert layout() == original
        assert window.evaluate("document.querySelector('.cr-scroll').scrollTop === 80")
        assert window.evaluate("document.querySelector('.cr-panel input:not([type=file])').value === '.'")
        tab(".cr-editor")
        assert window.evaluate("document.querySelector('.cr-text').value") == yaml
        click(".cr-check")
        wait("!document.querySelector('.cr-import').disabled")
        assert layout() == original
        resize(640, 480)
        assert window.evaluate("document.querySelector('.cr-text').clientHeight >= 150")
        resize(530, 720)
        assert window.evaluate("""document.querySelector('.cr-text').getBoundingClientRect().bottom <=
                                  document.querySelector('.cr-split .cr-list').getBoundingClientRect().top""")
        assert window.evaluate("""[...document.querySelectorAll('[data-slot=dialog-content], .cr-split, .cr-list')]
                                  .every(el => el.scrollWidth <= el.clientWidth + 1)""")
        click(".cr-import")
        click(".cr-edit")
        wait("document.querySelector('.cr-text')?.value.includes('custom.disks') === true")
        click(".cr-check")
        click(".cr-import")
        click(".clean-save")
        click(".clean-scan")
        wait("document.querySelectorAll('.clean-item').length === 1")
        wait("document.querySelector('.cr-report')?.textContent.includes('Disk usage') === true")
        assert window.evaluate("document.querySelector('.clean-item').textContent.includes('logs/example.log')")
        click('[data-slot=dialog-close]')
        click('[data-view="jobs"]')
        wait("document.querySelector('.job-panel details')?.textContent.includes('Disk usage') === true")
        assert log.is_file() and disk.is_file()
