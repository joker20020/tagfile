from contextlib import closing, contextmanager
import json
import os
import struct
import sys
from types import SimpleNamespace

import pytest

from tagfile.catalog.compat import Sidecar
from tagfile.platform import usn
from tagfile.workspace.registry import WorkspaceRegistry


@pytest.fixture
def store(tmp_path):
    root = tmp_path / "volume"
    (root / "files").mkdir(parents=True)
    (root / "other").mkdir()
    (root / "files" / "item.txt").write_text("initial")
    registry = WorkspaceRegistry(tmp_path / "profile")
    return registry.store(registry.open(root).id)


def cursor(store):
    with closing(store.search.connect()) as db:
        saved = db.execute("SELECT volume,root,journal,position FROM usn_cursor").fetchone()
        return usn.Cursor(*saved) if saved else None


def record(parent, position, *, major=2, directory=False, reason=1):
    # Unprivileged Windows records can carry a zero-length, redacted filename.
    return struct.pack("<IHHQQqqIIIIHH4x", 64, major, 0, 55, parent, position, 10, reason,
                       0, 0, 16 if directory else 0, 0, 60)


def reader(monkeypatch, store, pages):
    calls = []

    @contextmanager
    def fake_directory(root):
        def control(code, request=None):
            if code == usn._QUERY:
                return struct.pack("<Qqqq", 42, 40, 200, 50)
            assert code == usn._READ
            position, mask, close, timeout, wait, journal = struct.unpack("<qIIQQQ", request)
            assert (mask, close, timeout, wait, journal) == (0xffffffff, 0, 0, 0, 42)
            calls.append(position)
            return pages[position]
        yield "serial", control

    monkeypatch.setattr(usn, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(usn, "_directory", fake_directory)
    point = usn.Cursor("serial", str(store.root.stat().st_ino), "42", 100)
    return point, calls


def test_status_probes_read_access_without_consuming_changes(monkeypatch, store):
    pages = {200: struct.pack("<q", 200)}
    saved, calls = reader(monkeypatch, store, pages)
    assert usn.status(store.root, None) == "pending"
    assert usn.status(store.root, saved) == "enabled"
    expired = usn.Cursor(saved.volume, saved.root, saved.journal, 49)
    assert usn.status(store.root, expired) == "pending"
    pages[200] = b""
    assert usn.status(store.root, saved) == "unavailable"
    assert calls == [200] * 4


def test_multiple_pages_filter_boundary_and_duplicate_parents(monkeypatch, store):
    saved, calls = reader(monkeypatch, store, {
        100: struct.pack("<q", 150) + record(123, 101) + record(123, 117),
        150: struct.pack("<q", 260) + record(444, 150, directory=True, reason=0x2000)
             + record(333, 170, directory=True, reason=0x8000) + record(555, 200),
    })
    end, dirty = usn.read_changes(store.root, saved)
    assert calls == [100, 150]
    assert dirty == {"123", "444"} and end.position == 200
    assert usn.read_changes(store.root, end) == (end, set())
    assert calls == [100, 150]


@pytest.mark.parametrize("change", [
    {"volume": "another"}, {"journal": "another"}, {"root": "another"},
    {"position": 49}, {"position": 201},
])
def test_invalid_or_rolled_over_cursor_requires_baseline(monkeypatch, store, change):
    saved, calls = reader(monkeypatch, store, {})
    old = usn.Cursor(**{**vars(saved), **change})
    new, dirty = usn.read_changes(store.root, old)
    assert not calls and new.position == 200 and dirty is None


@pytest.mark.parametrize("page", [
    b"", struct.pack("<q", 100), struct.pack("<q", 200) + b"short",
    struct.pack("<q", 200) + record(1, 100, major=3),
    struct.pack("<q", 200) + record(1, 100)[:-1],
])
def test_incomplete_or_unrecognized_page_falls_back(monkeypatch, store, page):
    saved, _ = reader(monkeypatch, store, {100: page})
    assert usn.read_changes(store.root, saved) == (None, None)


@pytest.mark.parametrize("platform", ["linux", "darwin", "win32"])
def test_portable_path_for_other_platforms_or_denied_journal(monkeypatch, store, platform):
    def denied(root):
        assert platform == "win32"
        raise PermissionError
    monkeypatch.setattr(usn, "sys", SimpleNamespace(platform=platform))
    monkeypatch.setattr(usn, "_directory", denied)
    assert usn.status(store.root, None) == ("unavailable" if platform == "win32" else "unsupported")
    store.search.rebuild()
    item = store.root / "files" / "item.txt"
    item.rename(item.with_name("new.txt"))
    os.utime(item.parent, (1600000000, 1600000000))
    store.search.reconcile()
    assert cursor(store) is None
    assert store.list_entries("", 0, 10, "new.txt")["total"] == 1
    assert store.list_entries("", 0, 10, "item.txt")["total"] == 0


def test_checkpoint_advances_only_after_index_writes_and_is_scoped(monkeypatch, store):
    folder = store.root / "files"
    ref = str(folder.stat().st_ino)
    first = usn.Cursor("vol", "root", "journal", 100)
    last = usn.Cursor("vol", "root", "journal", 200)

    def changes(root, previous=None, **kwargs):
        return (last, {ref, "unknown-parent"}) if previous == first else (first, None)

    monkeypatch.setattr(usn, "read_changes", changes)
    store.search.rebuild()
    assert cursor(store) == first
    modified = folder.stat().st_mtime_ns
    (folder / "new.txt").touch()
    os.utime(folder, ns=(modified, modified))
    fingerprint = store.search.fingerprint
    checked = []

    def check(path):
        checked.append(path)
        return fingerprint(path)

    monkeypatch.setattr(store.search, "fingerprint", check)
    with monkeypatch.context() as interrupt:
        def fail(*args, **kwargs):
            raise RuntimeError("crash")
        interrupt.setattr(store.search, "write", fail)
        with pytest.raises(RuntimeError):
            store.search.reconcile()
    assert cursor(store) == first
    store.search.reconcile()
    assert checked == [folder, folder]
    assert cursor(store) == last
    assert store.list_entries("", 0, 10, "new.txt")["total"] == 1


def test_without_journal_detects_in_place_sidecar_edit(monkeypatch, store):
    monkeypatch.setattr(usn, "read_changes", lambda *a, **kw: (None, None))
    sidecar = Sidecar(store.root / "files" / "item.txt")
    sidecar.write(["first"])
    store.search.rebuild()
    folder = sidecar.path.parent
    previous = folder.stat().st_mtime_ns
    sidecar.path.write_text(json.dumps({"tags": [{"title": "second"}]}), encoding="utf-8")
    os.utime(sidecar.path, ns=(previous, previous + 5_000_000_000))
    os.utime(folder, ns=(previous, previous))
    store.search.reconcile()
    assert store.list_entries("", 0, 10, "+second")["total"] == 1
    assert store.list_entries("", 0, 10, "+first")["total"] == 0


def test_directory_replaced_by_a_file_drops_descendants(monkeypatch, store):
    store.search.rebuild()
    folder = store.root / "files"
    (folder / "item.txt").unlink()
    folder.rmdir()
    folder.touch()
    root_ref = str(store.root.stat().st_ino)
    monkeypatch.setattr(usn, "read_changes", lambda *a, **kw: (None, {root_ref}))
    store.search.reconcile()
    with closing(store.search.connect()) as db:
        assert not db.execute("SELECT path FROM search_files WHERE parent='files'").fetchall()
        assert not db.execute("SELECT path FROM usn_dirs WHERE path='files'").fetchall()
    assert store.list_entries("", 0, 10, "files")["entries"][0]["directory"] is False


def test_upgrade_populates_directory_references_without_rescanning(monkeypatch, store):
    store.search.rebuild()
    with closing(store.search.connect()) as db:
        db.executescript("DROP TABLE usn_cursor; DROP TABLE usn_dirs;")
    point = usn.Cursor("vol", "root", "journal", 100)
    monkeypatch.setattr(usn, "read_changes", lambda *a, **kw: (point, None))
    monkeypatch.setattr(store, "_walk", lambda *a, **kw: pytest.fail("unexpected traversal"))
    store.search.reconcile()
    with closing(store.search.connect()) as db:
        assert db.execute("SELECT count(*) FROM usn_dirs").fetchone()[0] == 3
    assert cursor(store) == point


@pytest.mark.skipif(sys.platform != "win32", reason="Requires a readable NTFS journal")
def test_live_unprivileged_journal_detects_offline_content_and_move(monkeypatch, store):
    folder = store.root / "files"
    item = folder / "item.txt"
    sidecar = Sidecar(item)
    sidecar.write(["before"])
    store.search.rebuild()
    initial = cursor(store)
    if not initial or usn.read_changes(store.root, initial)[1] is None:
        pytest.skip("No readable NTFS change journal")
    assert usn.status(store.root, initial) == "enabled"
    assert cursor(store) == initial
    original, visits = store._walk, []

    def observe(path, *args, **kwargs):
        visits.append(path)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(store, "_walk", observe)
    item.write_text("changed")
    store.search.reconcile()
    assert visits == [folder]
    assert cursor(store).position > initial.position
    visits.clear()
    sidecar.path.write_text(json.dumps({"tags": [{"title": "after"}]}), encoding="utf-8")
    store.search.reconcile()
    assert visits == [folder]
    assert store.list_entries("", 0, 10, "+after")["total"] == 1
    assert store.list_entries("", 0, 10, "+before")["total"] == 0
    visits.clear()
    item.rename(store.root / "other" / "renamed.txt")
    store.search.reconcile()
    assert set(visits) == {folder, store.root / "other"}
    assert store.list_entries("", 0, 10, "renamed.txt")["total"] == 1
    assert store.list_entries("", 0, 10, "item.txt")["total"] == 0
    visits.clear()
    store.search.reconcile()
    assert visits == []
