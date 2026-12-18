from contextlib import closing
import os
from time import monotonic, sleep
from uuid import uuid4

import pytest
from serpens import CommandContext

from tagfile.app import create_app
from tagfile.workspace.index_rules import IndexRules
from tagfile.workspace.registry import WorkspaceRegistry


@pytest.fixture
def store(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    registry = WorkspaceRegistry(tmp_path / "profile")
    return registry.store(registry.open(root).id)


def test_counts_use_index_only_deduplicate_and_respect_directory_scope(store, monkeypatch):
    root = store.root
    (root / "100%_A" / "sub").mkdir(parents=True)
    (root / "100%_A" / "1[Linux linux].md").touch()
    (root / "100%_A" / "sub" / "2[Linux Work].md").touch()
    (root / "100%_AB").mkdir()
    (root / "100%_AB" / "other[Work].txt").touch()
    store.search.rebuild()
    monkeypatch.setattr(store, "_walk", lambda *a, **kw: pytest.fail("unexpected enumeration"))
    assert store.search.directory_tags("", False) == []
    assert store.search.directory_tags("100%_A", False) == [{"title": "Linux", "count": 1}]
    assert store.search.directory_tags("100%_A", True) == [
        {"title": "Linux", "count": 2}, {"title": "Work", "count": 1}]
    assert store.search.directory_tags("", True)[1]["count"] == 2
    page = store.list_entries("100%_A", 0, 10, "+linux", direct=True)
    assert page["total"] == 1
    assert store.list_entries("100%_A", 0, 10, "+linux")["total"] == 2
    item = page["entries"][0]
    store.tag(item["id"], "virtual machine", str(uuid4()), item["revision"])
    assert store.search.directory_tags("100%_A", False)[1] == {"title": "virtual machine", "count": 1}
    assert store.list_entries("100%_A", 0, 10, '"+virtual machine"', direct=True)["total"] == 1


def test_defaults_prune_before_walking_and_leave_files_browsable(store, monkeypatch):
    for name in ("$Recycle.Bin", "System Volume Information", "Windows", "project/Windows", ".git"):
        target = store.root / name
        target.mkdir(parents=True)
        (target / "item[test].md").touch()
    original = os.scandir

    def guarded(folder):
        if folder in [store.root / name for name in ("$Recycle.Bin", "System Volume Information", "Windows")]:
            pytest.fail("system folder was traversed")
        return original(folder)

    with monkeypatch.context() as patch:
        patch.setattr(os, "scandir", guarded)
        store.search.rebuild()
    assert store.search.directory_tags("", True) == [{"title": "test", "count": 2}]
    assert store.list_entries("Windows", 0, 10)["total"] == 1
    assert store.list_entries("Windows", 0, 10, "+test")["total"] == 0


def test_saved_rules_prune_existing_rows_watch_writes_and_sync_without_changing_browse(store, tmp_path):
    root = store.root
    for name in ("Cache", "Cache2", "nested/node_modules", "code/tools/tmp", "code/tmp"):
        path = root / name
        path.mkdir(parents=True)
        (path / "note[tag].md").touch()
    (root / "error1.LOG").touch()
    store.search.rebuild()
    assert store.search.directory_tags("", True)[0]["count"] == 5
    profile = tmp_path / "profile"
    selected = iter([root / "Cache", root, tmp_path])
    app = create_app(device_dir=profile, pick_folder=lambda: next(selected))
    context = CommandContext()

    def call(command, **params):
        return app.commands[command].handler(context=context, **params)

    owner = {"workspaceId": store.workspace_id}
    assert call("workspace.chooseExclusion", action="open", **owner) == "Cache"
    for _ in range(2):
        with pytest.raises(ValueError):
            call("workspace.chooseExclusion", action="open", **owner)
    options = call("workspace.indexRules", scope="active", **owner)
    assert options["rules"]["system"] and "$RECYCLE.BIN" in options["defaults"]

    def change(rules):
        call("workspace.setIndexRules", scope="active", **owner, rules=rules)
        deadline = monotonic() + 6
        while monotonic() < deadline:
            job = call("workspace.indexes", scope="active")[0]["job"]
            if job["status"] == "completed":
                return
            assert job["status"] != "failed"
            sleep(0.02)
        pytest.fail("rule rebuild timed out")

    custom = {"system": True, "directories": ["Cache"],
              "patterns": ["node_modules", "code/**/tmp", "error?.log", "*.tmp"]}
    change(custom)
    store = WorkspaceRegistry(profile).store(store.workspace_id)
    assert store.search.rules.data == custom
    assert store.search.complete()
    assert store.search.directory_tags("", True) == [{"title": "tag", "count": 1}]
    assert store.list_entries("", 0, 10, "+tag")["entries"][0]["path"] == "Cache2/note[tag].md"
    assert store.list_entries("", 0, 10, "error")["total"] == 0
    item = store.list_entries("Cache", 0, 10)["entries"][0]
    store.tag(item["id"], "private", str(uuid4()), 0)
    (root / "junk.tmp").touch()
    store.search.refresh({"Cache": True, "junk.tmp": False})
    store.search.reconcile()
    virtual = [{"id": str(uuid4()), "path": "Cache/cloud.md", "directory": False, "tags": ["private"], "fields": {}}]
    store.search.apply_sync(virtual, {"Cache/cloud.md"}, [])
    assert store.list_entries("", 0, 10, "+private", virtual=virtual)["total"] == 0
    assert any(e["path"] == "Cache/cloud.md" for e in store.list_entries("Cache", 0, 10, virtual=virtual)["entries"])
    with closing(store.search.connect()) as db:
        assert not db.execute("SELECT 1 FROM search_dirs WHERE path='Cache'").fetchone()
        assert not db.execute("SELECT 1 FROM search_files WHERE path='junk.tmp'").fetchone()
    change(options["rules"])
    reopened = WorkspaceRegistry(profile).store(store.workspace_id)
    assert reopened.list_entries("", 0, 10, "+private")["total"] == 1
    assert reopened.search.directory_tags("", True)[0]["count"] == 5


def test_existing_index_upgrades_without_walking_or_preserving_system_entries(store, monkeypatch):
    (store.root / "Windows").mkdir()
    (store.root / "Windows" / "old[hidden].log").touch()
    (store.root / "keep[ok].txt").touch()
    store.search.rules = IndexRules({"system": False, "directories": [], "patterns": []})
    store.search.rebuild()
    with closing(store.search.connect()) as db, db:
        db.execute("DELETE FROM search_state WHERE id=3")
        db.execute("DROP TABLE search_labels")
    store.search.rules = IndexRules()
    monkeypatch.setattr(store, "_walk", lambda *a, **kw: pytest.fail("unexpected traversal"))
    store.search.reconcile()
    assert store.search.complete()
    assert store.search.directory_tags("", True) == [{"title": "ok", "count": 1}]
    assert store.list_entries("", 0, 10, "old")["total"] == 0


@pytest.mark.parametrize("pattern", ["../escape", "/root", "C:\\tmp", "a//b", "foo/../bar", ""])
def test_invalid_rule_is_rejected(pattern):
    with pytest.raises(ValueError):
        IndexRules({"system": True, "directories": [], "patterns": [pattern]})
