from threading import Event
from time import monotonic, sleep

import pytest
from serpens import CommandContext

from tagfile.app import create_app
from tagfile.jobs import Jobs
from tagfile.workspace.registry import WorkspaceRegistry
from tagfile.workspace.search_index import SearchIndex


def test_read_only_summaries_and_rebuild_inactive_workspace(tmp_path, monkeypatch):
    profile = tmp_path / "profile"
    registry = WorkspaceRegistry(profile)
    active, target, removed = (tmp_path / name for name in ("active", "other #1", "removed"))
    for folder in (active, target, removed):
        folder.mkdir()
    (target / "dir").mkdir()
    (target / "dir" / "one").touch()
    (target / "two").touch()
    other = registry.open(target).id
    absent = registry.open(removed).id
    current = registry.open(active).id
    removed.rename(tmp_path / "detached")
    app = create_app(device_dir=profile)
    context = CommandContext()

    def call(name, **values):
        return app.commands[name].handler(scope="active", context=context, **values)

    def states():
        return {row["workspaceId"]: row for row in call("workspace.indexes")}

    call("workspace.openPane", workspaceId=current, side="left")
    before = call("workspace.list")
    summaries = states()
    assert summaries[absent]["state"] == "offline"
    assert all(summaries[absent][key] is None for key in ("count", "bytes", "updatedAt", "usn"))
    with pytest.raises(FileNotFoundError):
        call("workspace.rebuildIndex", workspaceId=absent)
    with pytest.raises(KeyError):
        call("workspace.rebuildIndex", workspaceId="not-registered")
    path = target / ".tagfile" / "search.sqlite3"
    assert summaries[other]["state"] == "missing" and summaries[other]["count"] == 0
    assert not path.exists()
    path.write_bytes(b"broken index")
    assert states()[other]["state"] == "error"
    assert path.read_bytes() == b"broken index"

    started, resume = Event(), Event()
    original = SearchIndex.rebuild

    def rebuild(self, progress=None, **kwargs):
        progress(1, 0)
        started.set()
        assert resume.wait(10)
        return original(self, progress, **kwargs)

    monkeypatch.setattr(SearchIndex, "rebuild", rebuild)
    try:
        job = call("workspace.rebuildIndex", workspaceId=other)
        assert started.wait(5)
        assert call("workspace.rebuildIndex", workspaceId=other)["id"] == job["id"]
        running = states()[other]
        assert running["state"] == "rebuilding"
        assert running["job"]["completed"] == 1
    finally:
        resume.set()

    deadline = monotonic() + 8
    while (summary := states()[other])["state"] == "rebuilding" and monotonic() < deadline:
        sleep(0.02)
    assert summary["state"] == "ready" and summary["job"]["status"] == "completed"
    assert summary["count"] == 3 and summary["bytes"] == path.stat().st_size > 0
    assert summary["updatedAt"] > 0
    assert call("workspace.list") == before
    assert registry.index_statuses()[0]["updatedAt"] == summary["updatedAt"]


def test_index_timestamp_and_partial_rebuild(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "item.txt").touch()
    registry = WorkspaceRegistry(tmp_path / "profile")
    store = registry.store(registry.open(root).id)
    store.search.rebuild()
    initial, = registry.index_statuses()
    assert initial["count"] == 1
    sleep(0.02)
    store.search.write([], remove=["item.txt"])
    changed, = registry.index_statuses()
    assert changed["count"] == 0 and changed["updatedAt"] > initial["updatedAt"]
    assert registry.index_statuses() == [changed]

    def interrupt(*args):
        raise InterruptedError

    with pytest.raises(InterruptedError):
        store.search.rebuild(interrupt)
    assert registry.index_statuses()[0]["state"] == "partial"
    pending = {"path": "remote.txt", "directory": False, "description": "metadata only"}
    store.search.rebuild(virtual_entries=lambda workspace_id: [pending])
    rebuilt, = registry.index_statuses()
    assert rebuilt["state"] == "ready" and rebuilt["count"] == 2
    assert not (root / "remote.txt").exists()


def test_failed_scan_can_be_retried_without_duplicate_work(tmp_path, monkeypatch):
    profile = tmp_path / "profile"
    root = tmp_path / "empty"
    root.mkdir()
    registry = WorkspaceRegistry(profile)
    store = registry.store(registry.open(root).id)
    jobs = Jobs(profile)

    def submit():
        return store.search.queue_rebuild(jobs, lambda workspace_id: ())

    def finished():
        deadline = monotonic() + 5
        while store.search.rebuilding and monotonic() < deadline:
            sleep(0.02)
        return registry.index_statuses()[0]

    store.search.indexing = True
    with pytest.raises(RuntimeError):
        submit()
    assert not jobs.list(store.workspace_id)
    store.search.indexing = False

    def denied(*args):
        raise PermissionError

    with monkeypatch.context() as patch:
        patch.setattr(store, "index_tree", denied)
        first = submit()
        assert finished()["state"] == "failed"
    assert submit()["id"] != first["id"]
    result = finished()
    assert result["state"] == "ready" and result["count"] == 0 and result["updatedAt"]
    assert result["job"]["status"] == "completed"
