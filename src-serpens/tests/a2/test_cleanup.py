import os
from time import monotonic, sleep, time
from uuid import uuid4

import pytest

from tagfile.cleanup_service import CleanupService
from tagfile.jobs import Jobs
from tagfile.workspace import cleanup
from tagfile.workspace.records import read_json, write_json
from tagfile.workspace.registry import WorkspaceRegistry


@pytest.fixture
def service(tmp_path, monkeypatch):
    profile, root = tmp_path / "profile", tmp_path / "files"
    (root / "cache").mkdir(parents=True)
    registry = WorkspaceRegistry(profile)
    registry.open(root)
    engine = CleanupService(registry, Jobs(profile))
    monkeypatch.setattr(engine, "start", lambda: None)
    yield engine
    engine.jobs._executor.shutdown(wait=True)


def plan(mode="off", permanent=False, **changes):
    rule = {"name": "Temporary", "directory": "cache", "patterns": ["*.tmp"], "days": 7,
            "recursive": True, "enabled": True, "permanent": permanent, "minMiB": 0, **changes}
    return {"mode": mode, "hours": 24, "rules": [rule]}


def old(path):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_bytes(b"test")
    os.utime(path, (time() - 864000, time() - 864000))
    return path


def finished(service, key):
    deadline = monotonic() + 10
    while key in service.running and monotonic() < deadline:
        sleep(0.01)
    state = service.view(key)
    assert state["job"]["status"] == "completed", state["job"]
    return state


def test_manual_preview_revalidates_and_recycles_only_selected_files(service):
    key = service.registry.active_id
    store = service.registry.store(key)
    folder = store.root / "cache"
    keep = old(folder / "keep.tmp")
    changed = old(folder / "changed.tmp")
    target = old(folder / "sub" / "good.TMP")
    untouched = old(folder / "old.txt")
    (folder / "recent.tmp").touch()
    old(folder / ".tagfile-fake.tmp")
    old(folder / "Windows" / "system.tmp")
    old(folder / "sub" / ".ts" / "private.tmp")
    old(folder / "marked[project].tmp")
    marked = old(folder / "tagged.tmp")
    row = store.observe(marked)
    store.tag(row["id"], "important", str(uuid4()), 0)
    service.save(key, plan(), False)
    service.submit(key)
    preview = finished(service, key)
    rows = preview["items"]
    assert sorted(r["path"] for r in rows) == ["cache/changed.tmp", "cache/keep.tmp", "cache/sub/good.TMP"]
    assert target.is_file() and not store.files.trash()
    changed.write_bytes(b"keep changes")
    with pytest.raises(ValueError):
        service.submit(key, selection={"token": preview["token"], "indexes": [-1], "confirmed": True})
    selection = {"token": preview["token"], "indexes": [i for i,r in enumerate(rows) if r["path"] != "cache/keep.tmp"],
                 "confirmed": True}
    service.submit(key, selection=selection)
    result = finished(service, key)["job"]["result"]
    assert result["recycled"] == 1 and result["skipped"] == 1 and result["deleted"] == 0
    assert keep.exists() and changed.exists() and marked.exists() and untouched.exists() and not target.exists()
    with pytest.raises(ValueError):
        service.submit(key, selection=selection)
    row, = store.files.trash()
    store.files.restore(row["id"], str(uuid4()))
    assert target.read_bytes() == b"test"


def due(service, key):
    path = service._path(key)
    write_json(path, {**read_json(path), "next": time() - 1})
    service.tick()


def test_scheduled_preview_and_per_rule_deletion_with_safe_overlap(service):
    key = service.registry.active_id
    store = service.registry.store(key)
    folder = store.root / "cache"
    protected = old(folder / "both.tmp")
    target = old(folder / "only.tmp")
    assert service.view(key)["plan"]["mode"] == "off"
    service.save(key, plan("scan"), False)
    due(service, key)
    preview = finished(service, key)
    assert len(preview["items"]) == 2 and target.exists()
    config = plan("clean", True)
    config["rules"].extend(plan("clean", patterns=["both.*"])["rules"])
    with pytest.raises(PermissionError):
        service.save(key, config, False)
    service.save(key, config, True)
    assert not service.view(key)["items"]
    service.tick()
    assert protected.exists() and target.exists()
    due(service, key)
    state = finished(service, key)
    result = state["job"]["result"]
    assert result["deleted"] == 1 and result["deletedBytes"] == 4 and result["recycled"] == 1
    assert state["next"] > time() and not target.exists() and not protected.exists()
    assert [row["path"] for row in store.files.trash()] == ["cache/both.tmp"]
    assert store.list_entries("", 0, 10, "only.tmp")["total"] == 0
    service.forget(key)
    assert not service._path(key).exists()


def test_offline_and_relocated_spaces_do_not_inherit_automatic_deletion(service):
    key = service.registry.active_id
    store = service.registry.store(key)
    old(store.root / "cache" / "file.tmp")
    service.save(key, plan("clean", True), True)
    moved = store.root.with_name("moved")
    store.root.rename(moved)
    due(service, key)
    assert not service.running
    service.registry.locate(key, moved)
    assert service.view(key)["plan"]["mode"] == "off"
    assert (moved / "cache" / "file.tmp").is_file()


@pytest.mark.parametrize("changes", [{"directory": "../files"}, {"patterns": ["../*"]}, {"days": 0},
                                    {"directory": ".tagfile"}, {"permanent": "false"}, {"minMiB": -1}])
def test_bad_rules_rejected(service, changes):
    key = service.registry.active_id
    with pytest.raises((ValueError, TypeError)):
        service.save(key, plan(**changes), True)


def test_only_regular_unmanaged_files_in_scope(service):
    key = service.registry.active_id
    store = service.registry.store(key)
    folder = store.root / "cache"
    old(folder / "bound.taglink")
    old(folder / "a.tmp")
    old(folder / "other" / "b.tmp")
    old(folder / ".git" / "keep.tmp")
    old(folder / "sibling" / ".tagfile" / "workspace.json")
    old(folder / "sibling" / "keep.tmp")
    old(folder / "metadata.tmp")
    old(folder / ".ts" / "metadata.tmp.json")
    items, _ = cleanup.scan(store, plan(patterns=["*"], recursive=False), lambda *_: None)
    assert [r["path"] for r in items] == ["cache/a.tmp"]
    items, _ = cleanup.scan(store, plan(patterns=["*"]), lambda *_: None)
    assert sorted(r["path"] for r in items) == ["cache/a.tmp", "cache/other/b.tmp"]
    items, _ = cleanup.scan(store, plan(minMiB=1), lambda *_: None)
    assert items == []


def test_invalidated_preview_and_newly_tagged_files_never_purged(service):
    key = service.registry.active_id
    store = service.registry.store(key)
    target = old(store.root / "cache" / "keep.tmp")
    service.save(key, plan(permanent=True), True)
    service.submit(key)
    preview = finished(service, key)
    selection = {"token": preview["token"], "indexes": [0]}
    with pytest.raises(PermissionError):
        service.submit(key, selection=selection)
    service.previews[key]["expires"] = time() - 1
    with pytest.raises(ValueError):
        service.submit(key, selection={**selection, "confirmed": True})
    service.submit(key)
    preview = finished(service, key)
    row = store.observe(target)
    store.tag(row["id"], "save", str(uuid4()), 0)
    service.submit(key, selection={"token": preview["token"], "indexes": [0], "confirmed": True})
    assert finished(service, key)["job"]["result"]["skipped"] == 1
    assert target.exists()


def test_saved_schedule_after_restart_skips_missing_folder_and_can_be_paused(service):
    key = service.registry.active_id
    root = service.registry.get(key).root
    (root / "absent").mkdir()
    target = old(root / "cache" / "doc.tmp")
    config = plan("clean")
    config["rules"] += plan(directory="absent")["rules"]
    service.save(key, config, True)
    (root / "absent").rmdir()
    restarted = CleanupService(WorkspaceRegistry(service.directory.parent), service.jobs)
    due(restarted, key)
    result = finished(restarted, key)["job"]["result"]
    assert result["scanSkipped"] == 1 and result["recycled"] == 1
    assert not target.exists()
    restarted.save(key, {**config, "mode": "off"}, False)
    assert restarted.summary(key)["next"] is None


def test_hardlinks_and_changed_trash_are_protected(service, tmp_path, monkeypatch):
    key = service.registry.active_id
    store = service.registry.store(key)
    folder = store.root / "cache"
    hard = old(folder / "linked.tmp")
    (tmp_path / "outside").hardlink_to(hard)
    old(folder / "target.tmp")
    found, _ = cleanup.scan(store, plan(permanent=True), lambda *_: None)
    assert [r["path"] for r in found] == ["cache/target.tmp"]
    original = store.files.purge

    def replace(entry_id, operation, *, expected):
        (store._internal / "trash" / entry_id).write_bytes(b"changed")
        return original(entry_id, operation, expected=expected)

    monkeypatch.setattr(store.files, "purge", replace)
    result = cleanup.apply(store, found, lambda *_: None)
    assert result["deleted"] == 0 and result["recycled"] == 1 and result["skipped"] == 1
    assert hard.exists() and len(store.files.trash()) == 1


@pytest.mark.skipif(os.name != "nt", reason="Windows user temp preset")
def test_windows_temp_preset_is_limited_to_this_workspace(service, tmp_path, monkeypatch):
    store = service.registry.store(service.registry.active_id)
    local = store.root / "profile" / "AppData" / "Local"
    untouched = old(local / "another" / "outside.tmp")
    target = old(local / "Temp" / "sample.bin")
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    scope = cleanup.locations(store)["temp"]
    assert scope == "profile/AppData/Local/Temp"
    rows, _ = cleanup.scan(store, plan(directory=scope, patterns=["*"]), lambda *_: None)
    assert [row["path"] for row in rows] == [target.relative_to(store.root).as_posix()]
    assert target.is_file() and untouched.is_file()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert "temp" not in cleanup.locations(store)


def test_scan_limit_and_folder_identity_are_checked_before_deleting(service, monkeypatch):
    key = service.registry.active_id
    folder = service.registry.get(key).root / "cache"
    monkeypatch.setattr(cleanup, "BATCH_LIMIT", 2)
    for index in range(3):
        old(folder / f"{index}.tmp")
    service.save(key, plan(permanent=True), True)
    service.submit(key)
    preview = finished(service, key)
    assert len(preview["items"]) == 2 and preview["job"]["result"]["limited"]
    folder.rename(folder.with_name("old-folder"))
    for index in range(3):
        old(folder / f"{index}.tmp")
    service.submit(key, selection={"token": preview["token"], "indexes": [0, 1], "confirmed": True})
    result = finished(service, key)["job"]["result"]
    assert result["skipped"] == 2 and not result["deleted"]
    assert len(list(folder.iterdir())) == 3
