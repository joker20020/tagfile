import os
from pathlib import Path
from time import time
from types import SimpleNamespace

import pytest

from tagfile.workspace import cleanup, cleanup_rules as rules
from tagfile.workspace.registry import WorkspaceRegistry


SAMPLE = """
- id: custom.caches
  name: Old caches
  risk: L1
  category: dev
  delete: permanent
  days: 14
  targets:
    - paths: ['${WORKSPACE}/profiles/*/Cache', 'logs']
      include: ['**/*.tmp']
      exclude: ['**/keep/**', '*.locked.tmp']
"""


@pytest.fixture
def store(tmp_path):
    root = tmp_path / "space"
    root.mkdir()
    registry = WorkspaceRegistry(tmp_path / "profile")
    return registry.store(registry.open(root).id)


def old(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"test")
    stamp = time() - 50 * 86400
    os.utime(path, (stamp, stamp))
    return path


def scan(store, *entries):
    plan = cleanup.validate(store, {"mode": "off", "hours": 24, "rules": list(entries)})
    reports = []
    found, _ = cleanup.scan(store, plan, lambda *_: None, reports=reports)
    return {item["path"] for item in found}, reports


def test_roundtrip_multi_target_case_and_exclusions(store):
    rule, = rules.parse(SAMPLE)
    assert not rule["permanent"]
    assert rules.parse(rules.export([rule])) == [rule]
    assert not rules.parse(rules.export([{**rule, "permanent": True}]))[0]["permanent"]
    for name in ("profiles/a/Cache/sub/a.TMP", "profiles/b/Cache/b.tmp", "logs/c.tmp",
                 "profiles/c/Cache/keep/file.tmp", "logs/sub/keep/a.tmp", "logs/a.locked.tmp", "logs/custom.txt"):
        old(store.root / name)
    (store.root / "logs/new.tmp").touch()
    assert scan(store, rule) == ({"profiles/a/Cache/sub/a.TMP", "profiles/b/Cache/b.tmp", "logs/c.tmp"}, [])
    assert scan(store, {**rule, "recursive": False})[0] == {"profiles/b/Cache/b.tmp", "logs/c.tmp"}
    assert not scan(store, {**rule, "minMiB": 1})[0]
    with pytest.raises(ValueError):
        scan(store, rule, rule)


def test_discovery_and_scope(store, monkeypatch):
    home = store.root / "User[1]"
    outside = old(store.root.parent / "outside/file.tmp")
    monkeypatch.setattr(rules, "variables", lambda root: {"HOME": home, "TEMP": outside.parent})
    monkeypatch.setattr(rules, "current_os", lambda: "linux")
    directory = home / ".cache/google-chrome"
    old(directory / "Profile 1/Cache/data")
    old(directory / "Default/Code Cache/js/data")
    old(directory / "Default/Cache/Cookies")
    old(directory / "Default/Cache/Login Data")
    old(directory / "Default/Cache/indexedDB/private")
    old(directory / "Default/Cache/m.vhdx")
    old(directory / "Default/Cache/model.gguf")
    old(directory / "Default/other")
    builtins = rules.builtins()
    assert len(builtins) >= 16
    assert scan(store, builtins["browser.chrome"], builtins["system.temp"], builtins["gpu.shaders"])[0] == {
        "User[1]/.cache/google-chrome/Profile 1/Cache/data", "User[1]/.cache/google-chrome/Default/Code Cache/js/data"}
    assert outside.exists()
    with pytest.raises(ValueError):
        scan(store, {**builtins["browser.chrome"], "targets": rules.parse(SAMPLE)[0]["targets"]})


def test_drive_rejects_general_globs_and_allows_presets_without_walking_disk(tmp_path, monkeypatch):
    drive = SimpleNamespace(root=Path(tmp_path.anchor))
    monkeypatch.setattr(rules, "variables", lambda root: {"WORKSPACE": root})
    for rule in rules.builtins().values():
        list(cleanup._specs(drive, rule))
    for path in ("*/Cache", "${WORKSPACE}"):
        rule, = rules.parse(SAMPLE.replace("${WORKSPACE}/profiles/*/Cache", path))
        with pytest.raises(ValueError):
            list(cleanup._specs(drive, rule))


@pytest.mark.parametrize("policy", ["risk: L0", "risk: L1\n  action: report", "risk: L2\n  services: [demo]"])
def test_report_has_priority_over_legacy_deletion(store, policy):
    report, = rules.parse(SAMPLE.replace("risk: L1", policy))
    assert report["report"] and not report["permanent"]
    old(store.root / "logs/keep.tmp")
    old(store.root / "logs/remove.txt")
    legacy = dict(name="Legacy", directory="logs", patterns=["*"], days=1, minMiB=0,
                  permanent=True, recursive=True, enabled=True)
    matched, reports = scan(store, legacy, {**report, "permanent": True})
    assert matched == {"logs/remove.txt"}
    assert reports == [dict(name="Old caches", id="custom.caches", risk=report["risk"],
                            count=1, bytes=4, directory="logs")]
    assert cleanup.apply(store, [{"rule": report}], lambda *_: None)["skipped"] == 1


@pytest.mark.parametrize("path", ["../outside", "/var", "D:/files", "${HOME}", "${PATH}/x",
                                  "${HOME}/../x", "foo/**/cache", "logs/.git", ".tagfile", "Windows/System32"])
def test_invalid_targets(store, path):
    with pytest.raises(ValueError):
        scan(store, *rules.parse(SAMPLE.replace("logs", path)))


@pytest.mark.parametrize("text", [
    SAMPLE + SAMPLE, SAMPLE.replace("custom.caches", "dev.build"), SAMPLE.replace("14", "0"),
    SAMPLE.replace("risk: L1", "risk: L1\n  risk: L0"), SAMPLE.replace("risk: L1", "risk: L3"),
    SAMPLE.replace("days", "command"), SAMPLE.replace("14", "true"), "- &one [*one]",
    "- !!python/object:example {}", "中" * 45000,
])
def test_invalid_document(text):
    with pytest.raises(ValueError):
        rules.parse(text)
