from contextlib import closing
import os
import sqlite3

import pytest

from tagfile.workspace import index_storage
from tagfile.workspace.index_rules import IndexRules
from tagfile.workspace.registry import WorkspaceRegistry


@pytest.fixture
def space(tmp_path):
    root = tmp_path / "files"
    root.mkdir()
    registry = WorkspaceRegistry(tmp_path / "profile")
    return registry, registry.store(registry.open(root).id)


def legacy(store):
    with closing(sqlite3.connect(store.index_path)) as db, db:
        db.executescript("""
            CREATE TABLE workspace (id TEXT PRIMARY KEY,version INTEGER);
            CREATE TABLE search_files (path TEXT PRIMARY KEY,folded TEXT,folder INTEGER,extra TEXT,stamp INTEGER,parent TEXT);
            CREATE INDEX search_parent ON search_files(parent);
            CREATE INDEX search_order ON search_files(folder DESC, folded, path);
            CREATE TABLE search_values (path TEXT REFERENCES search_files(path) ON DELETE CASCADE,
              kind TEXT, value TEXT, PRIMARY KEY(path,kind,value)) WITHOUT ROWID;
            CREATE TABLE search_dirs (path TEXT PRIMARY KEY, modified INTEGER, sidecar INTEGER, stamp INTEGER);
            CREATE TABLE search_state (id INTEGER PRIMARY KEY, completed INTEGER);
            INSERT INTO search_state VALUES(1,123),(2,456000000);
        """)
        db.execute("INSERT INTO workspace VALUES(?,1)", (store.workspace_id,))
        db.execute("INSERT INTO search_state VALUES(3,?)", (store.search.rules.signature,))
        for path in ("İß/资料.txt", "ROOT.TXT", "İß/sub/document.txt"):
            db.execute("INSERT INTO search_files VALUES(?,?,0,'test',123,?)",
                       (path, path.casefold(), path.rpartition("/")[0]))
        db.execute("INSERT INTO search_values VALUES('İß/资料.txt','tag','blue')")
        db.execute("INSERT INTO search_values VALUES('İß/资料.txt','field:status','ok')")


def test_upgrade_without_disk_walk_preserves_paths_tags_and_order(space, monkeypatch):
    registry, store = space
    legacy(store)
    assert registry.index_statuses()[0]["count"] == 3
    with closing(sqlite3.connect(store.index_path)) as db:
        assert db.execute("SELECT version FROM workspace").fetchone() == (1,)
    monkeypatch.setattr(store, "_walk", lambda *a, **k: pytest.fail("unexpected walk"))
    assert store.search.complete()
    assert store.search.find("İß", ["+blue", "status:ok"], 8, lambda: None) == (1, ["İß/资料.txt"])
    assert store.search.find("", ["type:txt"], 8, lambda: None)[1] == ["İß/sub/document.txt", "İß/资料.txt", "ROOT.TXT"]
    assert store.search.directory_tags("İß", False) == [{"title": "blue", "count": 1}]
    assert registry.index_statuses()[0]["updatedAt"] == 456
    with closing(store.search.connect()) as db:
        assert db.execute("SELECT version FROM workspace").fetchone() == (2,)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    store.search.write([], remove=["İß"])
    assert store.search.find("", ["type:txt"], 8, lambda: None) == (1, ["ROOT.TXT"])
    assert not store.search.directory_tags("", True)


def test_upgrade_failure_rolls_back_all_tables(space, monkeypatch):
    _, store = space
    legacy(store)
    original = index_storage._ddl

    def fail(db, schema):
        if schema == index_storage.VIEWS:
            raise sqlite3.OperationalError("disk full")
        original(db, schema)

    with monkeypatch.context() as patch:
        patch.setattr(index_storage, "_ddl", fail)
        with pytest.raises(sqlite3.OperationalError):
            store.search.connect()
    with closing(sqlite3.connect(store.index_path)) as db:
        assert db.execute("SELECT version FROM workspace").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM search_files").fetchone()[0] == 3
        assert db.execute("SELECT count(*) FROM search_values").fetchone()[0] == 2
    assert store.search.complete()


def test_resume_rechecks_changed_directories_even_after_restart(space, tmp_path, monkeypatch):
    registry, store = space
    stable, changed = store.root / "stable", store.root / "changed"
    for folder in (stable, changed):
        folder.mkdir()
        (folder / "old.txt").touch()

    def stop(*_):
        raise InterruptedError

    with pytest.raises(InterruptedError):
        store.search.rebuild(stop)
    assert registry.index_statuses()[0]["resumable"]
    (changed / "old.txt").unlink()
    (changed / "new.txt").touch()
    os.utime(changed, (1600000000, 1600000000))
    reopened = WorkspaceRegistry(tmp_path / "profile").store(store.workspace_id)
    scan = os.scandir

    def track(path):
        assert path != stable
        return scan(path)

    monkeypatch.setattr(os, "scandir", track)
    result = reopened.search.rebuild()
    assert result["resumedDirectories"] >= 1
    assert result["entries"] == 4
    assert reopened.search.find("", ["type:txt"], 10, lambda: None)[1] == ["changed/new.txt", "stable/old.txt"]
    assert not registry.index_statuses()[0]["resumable"]


def test_mid_directory_interruption_does_not_publish_partial_folder(space):
    _, store = space
    for i in range(520):
        (store.root / str(i)).touch()

    def stop(*_):
        raise InterruptedError

    with pytest.raises(InterruptedError):
        store.search.rebuild(stop)
    (store.root / "100").unlink()
    assert store.search.rebuild()["entries"] == 519
    assert store.search.find("", [], 8, lambda: None)[0] == 519


def test_development_rules_are_opt_in_and_invalidate_checkpoint(space):
    _, store = space
    folder = store.root / "project" / "node_modules"
    folder.mkdir(parents=True)
    (folder / "a.txt").touch()
    old = {"patterns": ["*.tmp"], "system": True, "directories": []}
    assert IndexRules(old).signature == IndexRules(dict(old, development=False)).signature
    assert store.search.rebuild()["entries"] == 3

    def stop(*_):
        raise InterruptedError

    with pytest.raises(InterruptedError):
        store.search.rebuild(stop)
    store.search.rules = IndexRules(dict(old, development=True))
    assert store.search.rebuild() == {"entries": 1}
    assert (folder / "a.txt").is_file()
    store.search.rules = IndexRules(old)
    assert store.search.rebuild() == {"entries": 3}


def test_compact_preserves_search_and_returns_real_size(space):
    _, store = space
    store.search.write([{"path": "docs/" + str(i) + ".txt", "directory": False, "tags": ["blue"]}
                        for i in range(2000)])
    store.search.write([{"path": "keep.txt", "directory": False, "tags": ["green"]}], remove=["docs"])
    size = store.index_path.stat().st_size
    result = store.search.compact(lambda *_: None)
    assert result["before"] == size
    assert result["reclaimed"] == size - store.index_path.stat().st_size > 0
    assert store.search.find("", ["+green"], 8, lambda: None) == (1, ["keep.txt"])


def test_match_parent_name_metadata_and_path_boundaries(space):
    _, store = space
    store.search.write([
        {"path": "nested/Foo/file.txt", "directory": False, "description": "bar", "tags": ["work"]},
        {"path": "other/FOO.txt", "directory": False, "tags": ["work"]},
        {"path": "folder", "directory": True, "description": "foo"},
    ])
    find = store.search.find
    assert find("", ["foo"], 1, lambda: None) == (3, ["folder"])
    assert find("", ["foo", "+work"], 1, lambda: None, offset=1) == (2, ["other/FOO.txt"])
    assert find("", ["foo", "type:txt"], 8, lambda: None, offset=5) == (2, [])
    assert find("", ["foo/file"], 8, lambda: None) == (1, ["nested/Foo/file.txt"])
    assert find("", ["txt work bar"], 8, lambda: None) == (1, ["nested/Foo/file.txt"])
    assert find("nested", ["foo"], 8, lambda: None, direct=True) == (0, [])
    assert find("nested", ["foo"], 8, lambda: None, virtual=[{"path": "nested/Foo/file.txt"}]) == (0, [])
