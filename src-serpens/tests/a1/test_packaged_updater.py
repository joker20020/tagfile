"""Release integration using an ephemeral key and small local fixtures."""

import base64
from importlib.util import module_from_spec, spec_from_file_location
from io import BytesIO
from pathlib import Path
import shutil
import sys

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from serpens.__main__ import load_app
from serpens.config import ProjectConfig
from serpens.ipc.authority import Peer
from serpens.plugins import prepare_plugins
from serpens_updater.updater import Settings, Updater


def test_release_config_and_update_roundtrip(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[3]
    spec = spec_from_file_location("release", root / "scripts/release.py")
    release = module_from_spec(spec)
    spec.loader.exec_module(release)
    version = release.release_version()
    key = Ed25519PrivateKey.generate()
    monkeypatch.setenv("TAGFILE_UPDATE_PUBLIC_KEY", base64.b64encode(key.public_key().public_bytes_raw()).decode())
    monkeypatch.setenv("TAGFILE_UPDATE_PRIVATE_KEY", key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
    ).decode())
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setattr(sys, "path", list(sys.path))
    for file in ("serpens.toml", "capabilities.toml"):
        shutil.copy2(release.DESKTOP / file, tmp_path)
    shutil.copytree(release.DESKTOP / "icons", tmp_path / "icons")
    release.DESKTOP = tmp_path
    release.configure()
    settings = Settings.load(tmp_path / "updater.toml")
    for mode in ("brownfield", "isolation"):
        config = ProjectConfig.load(tmp_path, mode=mode)
        app = load_app(config)
        for platform, suffix in (("windows", "setup.exe"), ("linux", "amd64.deb")):
            plan = prepare_plugins(config, app, platform=platform)
            with plan.activate(app) as plugins:
                assert app.commands["updater.status"].handler(channel="stable")["state"] == "idle"
                for action in ("check", "download", "install"):
                    for window in ("main", "tray"):
                        allowed = plugins.authority.allows(Peer(window, platform, "app"), f"updater:{action}", "stable")
                        assert allowed == (window == "main")
            (tmp_path / f"tagfile-{version}-{mode}-{suffix}").write_bytes(f"{platform}-{mode}".encode())

    release.sign(tmp_path, version)
    path = tmp_path / "latest.json"
    release.verify_previous(path, "999.0.0")
    with pytest.raises(ValueError):
        release.verify_previous(path, version)
    for platform in ("windows", "linux"):
        for mode in ("brownfield", "isolation"):
            for current, expected in (("0.3.1", "available"), ("0.3.2", "available"), ("0.3.3", "available"),
                                      ("0.3.4", "available"), ("0.3.5", "available"), ("0.3.6", "available"),
                                      ("0.3.7", "available"), ("0.3.8", "available"), ("0.3.9", "available"),
                                      (version, "up_to_date")):
                client = Updater(settings, "tagfile", current, f"{platform}-x86_64-{mode}", tmp_path,
                                 fetch=lambda _: BytesIO(path.read_bytes()))
                assert client.check()["state"] == expected
                if expected == "available":
                    assert client.release.notes == (root / f"docs/releases/v{version}.md").read_text(encoding="utf-8")
                client.close()
