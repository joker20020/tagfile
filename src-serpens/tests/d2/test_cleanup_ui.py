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
    with windows_host(create_app(device_dir=profile), visible=False) as host:
        window = host.windows["main"]

        def wait(expression):
            host.wait(lambda: window.evaluate(expression), expression)

        def click(selector):
            button = f"document.querySelector({json.dumps(selector)})"
            wait(f"!!{button} && !{button}.disabled")
            window.evaluate(f"{button}.click(); null")

        def library():
            wait("!!document.querySelector('.cr-library')")
            window.evaluate("document.querySelector('.cr-library').dispatchEvent(new MouseEvent('mousedown',{bubbles:true})); null")

        click('[data-view="workspaces"]')
        click(".workspace-cleanup")
        library()
        click('[data-clean-id="system.logs"] button')
        wait("!!document.querySelector('.clean-permanent')")
        library()
        click(".cr-editor")
        yaml = """- id: custom.disks
  name: Disk usage
  risk: L0
  category: dev
  targets:
    - paths: [VMs]
"""
        window.evaluate(f"document.querySelector('.cr-text').value = {json.dumps(yaml)};"
                        "document.querySelector('.cr-text').dispatchEvent(new Event('input',{bubbles:true})); null")
        click(".cr-check")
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
