"""Exercise the release UI and real updater with an isolated signed test feed."""
import base64
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from io import BytesIO
from pathlib import Path
import shutil
import sys
from threading import Event

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from serpens.__main__ import _host, load_app
from serpens.config import ProjectConfig
from serpens.plugins import prepare_plugins
from serpens_updater.manifest import sign_manifest
from serpens_updater.updater import Updater

from tagfile.app import create_app
from tagfile.update_settings import REPOSITORY


def test_update_helpers(tmp_path, monkeypatch):
    app = create_app(device_dir=tmp_path)
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda url: opened.append(url) or True)
    visit = app.commands["settings.updates.open"].handler
    assert not visit(page="https://invalid.example")
    assert visit(page="repository") and visit(page="releases")
    assert opened == [REPOSITORY, REPOSITORY + "/releases/latest"]
    render = app.commands["settings.updates.notes"].handler
    result = render(scope="notes", notes="### 日志\n\n- **修复**\n- [示例](https://example.org)\n<script>x</script>\n![外部](https://example.net)")
    assert "<h3>日志</h3>" in result["html"] and "<strong>修复</strong>" in result["html"]
    assert not any(token in result["html"] for token in ("<script", "<img", "href=", "https:"))
    assert not render(scope="notes", notes="中" * 4096)["truncated"]


@pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows WebView2")
@pytest.mark.parametrize("mode", ["brownfield", "isolation"])
def test_update_panel_with_retry_and_progress(mode, tmp_path, monkeypatch):
    from serpens.host.webview2_loader import resolve_loader

    root = Path(__file__).resolve().parents[3]
    project = root / "src-serpens"
    if not (project / mode / "index.html").exists():
        pytest.skip("Stage the desktop assets first")
    spec = spec_from_file_location("release", root / "scripts/release.py")
    release = module_from_spec(spec)
    spec.loader.exec_module(release)
    desktop = tmp_path / "app"
    desktop.mkdir()
    for name in ("serpens.toml", "capabilities.toml"):
        shutil.copy2(project / name, desktop)
    for name in (mode, "sdk", "frame", "icons"):
        shutil.copytree(project / name, desktop / name)
    key = Ed25519PrivateKey.generate()
    monkeypatch.setenv("TAGFILE_UPDATE_PUBLIC_KEY", base64.b64encode(key.public_key().public_bytes_raw()).decode())
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "data"))
    monkeypatch.setattr(sys, "path", list(sys.path))
    release.DESKTOP = desktop
    release.configure()
    config = ProjectConfig.load(desktop, mode=mode)
    app = load_app(config)
    binary = b"x" * (512 * 1024)
    url = "https://example.invalid/update.exe"
    feed = sign_manifest({
        "app": "tagfile", "channel": "stable", "version": "99.0.0", "schema": 1,
        "notes": "### 修复\n\n- **窗口**和 `托盘`",
        "artifacts": {f"windows-x86_64-{mode}": {
            "url": url, "size": len(binary), "sha256": sha256(binary).hexdigest(),
        }},
    }, key)
    proceed = Event()
    attempts = []

    offsets = []

    class PartialBody(BytesIO):
        def read1(self, n):
            if self.tell():
                raise TimeoutError
            return super().read1(n)

    class ResumedBody(BytesIO):
        status = 206
        headers = {"Content-Range": f"bytes {len(binary)//2}-{len(binary)-1}/{len(binary)}"}

        def read1(self, n):
            if not proceed.wait(12):
                raise TimeoutError
            return super().read1(n)

    def fetch(endpoint, *, timeout, deadline, offset):
        attempts.append(endpoint)
        if endpoint != url:
            if attempts.count(endpoint) == 1:
                raise TimeoutError
            return BytesIO(feed)
        offsets.append(offset)
        if len(offsets) == 1:
            return PartialBody(binary)
        if len(offsets) <= 3:
            raise TimeoutError
        return ResumedBody(binary[offset:])

    monkeypatch.setattr(Updater, "start", lambda client: None)
    monkeypatch.setattr("serpens_updater.updater.fetch_https", fetch)
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda link: opened.append(link) or True)
    profile = tmp_path / "profile"
    with prepare_plugins(config, app, platform="windows").activate(app) as plugins:
        with _host(config, app, profile, resolve_loader(), plugins, visible=True) as host:
            plugins.notify("app_ready", host.handle, profile)
            window = host.windows["main"]

            def wait(js):
                host.wait(lambda: window.evaluate(js), js, timeout=8)

            def click(selector):
                window.evaluate(f"""document.querySelector('{selector}').click(); null""")

            wait('!!document.querySelector(\'[data-view="settings"]\')')
            click('[data-view="settings"]')
            wait(f"document.querySelector('.current-version')?.textContent === '当前版本 v{config.version}'")
            click(".updates a")
            host.wait(lambda: opened == [REPOSITORY], "project URL")
            wait("document.querySelector('.update-actions button')?.disabled === false")
            click(".update-actions button")
            wait("document.querySelector('.release-markdown h3')?.textContent === '修复'")
            wait("document.querySelector('.release-markdown strong')?.textContent === '窗口'")
            wait("document.querySelector('.update-actions [data-variant=default]')?.disabled === false")
            click(".update-actions [data-variant=default]")
            wait("document.querySelector('.updates [data-slot=badge]')?.textContent.includes('即将重试')")
            assert not window.evaluate("!!document.querySelector('.updates [role=alert]')")
            wait("document.querySelector('.updates [role=alert]')?.textContent.includes('下载中断')")
            assert attempts.count(url) == 3
            wait("document.querySelector('.update-actions [data-variant=default]')?.textContent.includes('继续下载')")
            wait("document.querySelector('.update-actions [data-variant=default]')?.disabled === false")
            click(".update-actions [data-variant=default]")
            try:
                # The interrupted transfer already shows 50%. Wait for the resumed
                # request itself before checking the range and progress.
                host.wait(lambda: len(offsets) >= 4, "resumed download request", timeout=8)
                wait("document.querySelector('.download-progress')?.textContent.includes('50%')")
                wait("document.querySelector('.download-progress [role=progressbar]')?.getAttribute('aria-valuenow') === '50'")
                assert offsets == [0] + [len(binary) // 2] * 3 and len(attempts) == 6
                click('[data-view="files"]')
                click('[data-view="settings"]')
                wait("document.querySelector('.download-progress')?.textContent.includes('50%')")
            finally:
                proceed.set()
            wait("document.querySelector('.download-progress')?.textContent.includes('已下载并通过校验')")
            wait("document.querySelector('.update-actions [data-variant=default]')?.textContent.includes('安装更新')")
            assert not host.quit_requested.is_set()
