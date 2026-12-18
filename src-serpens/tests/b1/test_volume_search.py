import os
from concurrent.futures import CancelledError, ThreadPoolExecutor
from threading import Event
from uuid import uuid4

import pytest
from serpens import CommandContext

from tagfile.app import create_app
from tagfile.catalog.compat import Sidecar
from tagfile.workspace.registry import WorkspaceRegistry


@pytest.fixture
def store(tmp_path):
    root = tmp_path / "volume"
    root.mkdir()
    (root / "VMs").mkdir()
    registry = WorkspaceRegistry(tmp_path / "profile")
    return registry.store(registry.open(root).id)


def titles(data):
    return [child["title"] for group in data["groups"] for child in group["children"]]


def test_unpaired_surrogates_do_not_abort_a_scan_or_a_watch_batch(store):
    folder = store.root / "VMs"
    # NTFS can contain unpaired UTF-16 code units. On POSIX, undecodable
    # filename bytes also appear as surrogates through os.scandir.
    bad = ".\udc6d\udc73\udc79\udc73" if os.name == "nt" else os.fsdecode(b".\xff")
    invalid = folder / bad
    invalid_dir = folder / (bad + "[folder]")
    good = folder / "资料📁[项目].txt"
    good.touch()
    try:
        invalid.touch()
        invalid_dir.mkdir()
        result = store.rescan(lambda *_: None)
        assert result == {"entries": 2, "skippedNames": 2}
        assert store.search.complete()
        assert [row["name"] for row in store.list_entries("VMs", 0, 10)["entries"]] == [good.name]
        assert store.list_entries("", 0, 10, "+项目")["total"] == 1
        other = folder / "next.txt"
        other.touch()
        store.search.refresh({f"VMs/{bad}": False, f"VMs/{bad}[folder]": True, "VMs/next.txt": False})
        assert store.list_entries("", 0, 10, "next.txt")["total"] == 1
        assert invalid.is_file() and invalid_dir.is_dir()
    finally:
        invalid.unlink(missing_ok=True)
        if invalid_dir.is_dir():
            invalid_dir.rmdir()


def test_auto_collect_and_restore_previously_saved_tags(store, tmp_path):
    row = store.list_entries("", 0, 10)["entries"][0]
    saved = store.tags(row["id"], ["virtual machine", "Virtual Machine"], str(uuid4()), 0)
    assert titles(store.catalog.read()) == ["virtual machine"]
    # v0.3.8 stored the entry correctly but had no collection configured.
    store.catalog.path.unlink()
    app = create_app(device_dir=tmp_path / "profile")
    context = CommandContext()
    app.commands["workspace.activate"].handler(scope="active", workspaceId=store.workspace_id, context=context)
    view = app.commands["catalog.read"].handler(
        scope="active", workspaceId=store.workspace_id, directory="", context=context,
    )
    assert titles(view) == ["virtual machine"]
    assert view["collectMax"] == 1000
    assert not store.catalog.path.exists()
    store.tag(row["id"], "new", str(uuid4()), saved["revision"])
    assert set(titles(store.catalog.read())) == {"new", "virtual machine"}


def test_explicit_collection_limits_are_preserved(store):
    row = store.list_entries("", 0, 10)["entries"][0]
    store.catalog.collection(0)
    store.tag(row["id"], "private", str(uuid4()), 0)
    assert titles(store.catalog.read()) == []
    store.catalog.collection(1)
    store.tag(row["id"], "other", str(uuid4()), 1)
    assert len(titles(store.catalog.read())) == 1


def test_indexed_search_avoids_traversal_and_includes_external_tags(store, monkeypatch):
    row = store.list_entries("", 0, 10)["entries"][0]
    store.tag(row["id"], "virtual machine", str(uuid4()), 0)
    nested = store.root / "VMs" / "disk.vhdx"
    nested.touch()
    Sidecar(nested).write(["virtual machine"])
    restricted = store.root / "protected"
    restricted.mkdir()
    (store.root / "photo[travel].jpg").touch()
    original = os.scandir
    visited = []

    def scan(path):
        if path == restricted:
            raise PermissionError
        if path in (store.root, nested.parent):
            visited.append(path)
        return original(path)

    monkeypatch.setattr(os, "scandir", scan)
    query = '"+virtual machine"'
    store.rescan(lambda *_: None)
    assert visited
    visited.clear()
    assert [r["path"] for r in store.list_entries("", 0, 20, query)["entries"]] == ["VMs", "VMs/disk.vhdx"]
    assert store.list_entries("", 0, 20, "+travel")["total"] == 1
    assert store.list_entries("VMs", 0, 20, query)["total"] == 1
    assert not visited
    with pytest.raises(PermissionError):
        store.list_entries("protected", 0, 20)


def test_recursive_search_releases_edit_lock_and_obeys_cancellation(store):
    row = store.list_entries("", 0, 10)["entries"][0]
    store.rescan(lambda *_: None)
    blocked, stop = Event(), Event()
    calls = 0

    def check():
        nonlocal calls
        calls += 1
        if calls > 1:
            blocked.set()
            if not stop.wait(5):
                raise TimeoutError
            raise CancelledError

    with ThreadPoolExecutor(max_workers=2) as pool:
        task = pool.submit(store.list_entries, "", 0, 10, "disk", check_cancelled=check)
        try:
            assert blocked.wait(2)
            edit = pool.submit(store.tag, row["id"], "virtual machine", str(uuid4()), 0)
            assert edit.result(3)["tags"] == ["virtual machine"]
        finally:
            stop.set()
        with pytest.raises(CancelledError):
            task.result(2)


def test_rescan_visits_each_directory_once(store, monkeypatch):
    for index in range(270):
        (store.root / "VMs" / f"drive{index}").touch()
    scan = os.scandir
    visits = []

    def count(path):
        if path == store.root / "VMs":
            visits.append(path)
        return scan(path)

    monkeypatch.setattr(os, "scandir", count)
    assert store.rescan(lambda *_: None) == {"entries": 271}
    page = store.list_entries("VMs", 256, 20, "drive")
    assert page["total"] == 270 and len(page["entries"]) == 14 and page["nextOffset"] is None
    assert len(visits) == 1


def test_search_is_persistent_and_edits_are_immediate(store, tmp_path, monkeypatch):
    [row] = store.list_entries("", 0, 10, "type:folder")["entries"]
    store.tag(row["id"], "virtual machine", str(uuid4()), 0)
    store.field(row["id"], "状态", "可用", str(uuid4()), 1)
    registry = WorkspaceRegistry(tmp_path / "profile")
    reopened = registry.store(store.workspace_id)
    monkeypatch.setattr(reopened, "index_tree", lambda *_: pytest.fail("unexpected scan"))
    assert reopened.list_entries("", 0, 10, '"+virtual machine" 状态:可用')["total"] == 1
    assert reopened.list_entries("", 0, 10, 'untagged')["total"] == 0
    reopened.tag(row["id"], "virtual machine", str(uuid4()), 2, remove=True)
    assert reopened.list_entries("", 0, 10, '"+virtual machine"')["total"] == 0
    assert reopened.list_entries("", 0, 10, 'untagged')["total"] == 1


def test_real_watch_updates_only_changed_paths(store, monkeypatch):
    from time import monotonic, sleep
    from tagfile.workspace.watch import WorkspaceWatch

    store.rescan(lambda *_: None)
    watcher = WorkspaceWatch()
    watcher.watch(store.workspace_id, store.root, lambda: None, refresh=store.search.refresh)
    original = store.index_tree

    def no_rescan(directory, *args):
        assert directory
        return original(directory, *args)

    monkeypatch.setattr(store, "index_tree", no_rescan)

    def eventually(query, expected):
        end = monotonic() + 6
        while monotonic() < end:
            if store.list_entries("", 0, 10, query)["total"] == expected:
                return
            sleep(.08)
        pytest.fail(query)

    try:
        file = store.root / "VMs" / "external.vhdx"
        file.touch()
        eventually("external.vhdx", 1)
        Sidecar(file).write(["disk"])
        eventually("+disk", 1)
        renamed = file.rename(file.with_name("new.vhdx"))
        eventually("new.vhdx", 1)
        renamed.unlink()
        eventually("type:vhdx", 0)
        eventually("type:folder", 1)
    finally:
        watcher.forget(store.workspace_id)


def test_reconciliation_finds_offline_changes_and_prunes_stale_paths(store):
    old = store.root / "old.txt"
    old.touch()
    store.rescan(lambda *_: None)
    old.rename(store.root / "fresh.txt")
    done = Event()
    store.search.start(done.set)
    assert done.wait(5)
    assert not store.search.failed
    assert [r["name"] for r in store.list_entries("", 0, 10, "type:txt")["entries"]] == ["fresh.txt"]
    assert store.list_entries("", 0, 10, "old.txt")["total"] == 0


def test_directory_event_batch_indexes_nested_changes_only_once(store, monkeypatch):
    store.rescan(lambda *_: None)
    directory = store.root / "VMs" / "new"
    directory.mkdir()
    paths = {"VMs/new": True}
    for number in range(100):
        file = directory / f"{number}.dat"
        file.touch()
        paths[file.relative_to(store.root).as_posix()] = True
    visits = []
    original = store._entry

    def count(path, *args, **kwargs):
        visits.append(path)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(store, "_entry", count)
    store.search.refresh(paths)
    assert visits == [directory]
    assert store.list_entries("", 0, 20, "type:dat")["total"] == 100


def test_portable_index_reopens_on_another_device_without_a_walk(store, tmp_path, monkeypatch):
    from contextlib import closing

    row = store.list_entries("", 0, 10)["entries"][0]
    store.tag(row["id"], "virtual machine", str(uuid4()), 0)
    store.rescan(lambda *_: None)
    assert store.index_path == store.root / ".tagfile" / "search.sqlite3"
    assert store.index_path.exists()
    assert not store.links.bindings.is_relative_to(store.root)
    with closing(store.search.connect()) as db:
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='files'").fetchone()
    mounted = tmp_path / "other-slot"
    store.root.rename(mounted)
    registry = WorkspaceRegistry(tmp_path / "other-profile")
    reopened = registry.store(registry.open(mounted).id)
    monkeypatch.setattr(reopened, "_walk", lambda *_a, **_kw: pytest.fail("unexpected walk"))
    reopened.search.reconcile()
    assert reopened.list_entries("", 0, 20, '+"virtual machine"')["total"] == 1
    assert reopened.device_path.exists()
    assert reopened.device_path != store.device_path


def test_offline_changes_only_list_modified_directories(store, monkeypatch):
    untouched = store.root / "untouched"
    untouched.mkdir()
    (untouched / "keep.txt").touch()
    store.rescan(lambda *_: None)
    changed = store.root / "VMs"
    (changed / "new").mkdir()
    (changed / "new" / "disk.txt").touch()
    os.utime(changed, (1600000000, 1600000000))
    scan, visits = os.scandir, []

    def count(path):
        if path in (store.root, changed, untouched, changed / "new"):
            visits.append(path)
        return scan(path)

    monkeypatch.setattr(os, "scandir", count)
    store.search.reconcile()
    store.search.reconcile()
    assert visits == [changed, changed / "new"]
    assert store.list_entries("", 0, 20, "type:txt")["total"] == 2


def test_damaged_index_recovered_and_hard_link_refused(store, tmp_path):
    store.index_path.write_bytes(b"not a database")
    store.search.reconcile()
    assert store.list_entries("", 0, 20, "type:folder")["total"] == 1
    assert list(store.index_path.parent.glob("search-*.damaged"))
    with store.search.connect() as db:
        db.execute("UPDATE workspace SET id=?", (str(uuid4()),))
    db.close()
    store.search.reconcile()
    assert list(store.index_path.parent.glob("search-*.incompatible"))
    other = tmp_path / "unrelated"
    other.write_text("private")
    store.index_path.unlink()
    store.index_path.hardlink_to(other)
    with pytest.raises(ValueError):
        store.search.reconcile()
    assert other.read_text() == "private"
