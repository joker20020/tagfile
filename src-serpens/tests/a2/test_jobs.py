from threading import Event
from uuid import uuid4

import pytest
from serpens.runtime import CommandContext

from tagfile.app import create_app
from tagfile.jobs import Jobs
from tagfile.workspace.watch import WorkspaceWatch


def test_jobs_persist_their_workspace_and_checkout_result(tmp_path):
    queue = Jobs(tmp_path)
    completed = Event()
    job = queue.submit("photos", "scan", lambda progress: {"files": 7},
                       notify=lambda value: completed.set() if value["status"] == "completed" else None)
    assert completed.wait(5)
    assert Jobs(tmp_path).get("photos", job["id"])["result"] == {"files": 7}
    assert Jobs(tmp_path).get("other-space", job["id"]) is None


def test_cancelled_work_does_not_report_completed(tmp_path):
    queue = Jobs(tmp_path)
    started, release, settled = Event(), Event(), Event()

    def work(progress):
        started.set()
        release.wait(5)
        progress(1, 2)
        return {"finished": True}

    job = queue.submit("files", "test", work, notify=lambda value: settled.set() if value["status"] == "cancelled" else None)
    assert started.wait(5)
    try:
        assert not queue.delete("files", job["id"])
        assert queue.get("files", job["id"])["status"] == "running"
        queue.cancel("files", job["id"])
    finally:
        release.set()
    assert settled.wait(5)
    assert queue.get("files", job["id"])["status"] == "cancelled"
    assert queue.delete("files", job["id"])
    queue._executor.shutdown(wait=True)
    assert not Jobs(tmp_path).list("files")


@pytest.mark.parametrize("status", ("completed", "failed", "cancelled", "interrupted"))
def test_delete_persists_only_for_the_owner_and_keeps_result_files(tmp_path, status):
    output = tmp_path / "copied.txt"
    output.write_text("copied content", encoding="utf-8")
    queue = Jobs(tmp_path)
    record = {"id": str(uuid4()), "workspaceId": "owner", "kind": "copy", "status": status,
              "created": 1, "result": {"path": str(output)}}
    queue._write(record)

    assert not queue.delete("another-space", record["id"])
    assert queue.list("owner") == [record]
    assert queue.delete("owner", record["id"])
    assert not queue.delete("owner", record["id"])
    assert Jobs(tmp_path).get("owner", record["id"]) is None
    assert output.read_text(encoding="utf-8") == "copied content"


def test_delete_command_requires_the_active_workspace(tmp_path):
    first, second = tmp_path / "a", tmp_path / "b"
    first.mkdir()
    second.mkdir()
    picks = iter((first, second))
    device = tmp_path / "device"
    app = create_app(pick_folder=lambda: next(picks), device_dir=device)
    context = CommandContext()
    choose = app.commands["workspace.choose"].handler
    owner = choose(action="open", context=context)["id"]
    unrelated = choose(action="open", context=context)["id"]
    queue = Jobs(device)
    record = {"id": str(uuid4()), "workspaceId": owner, "kind": "scan", "status": "completed", "created": 1}
    queue._write(record)
    command = app.commands["jobs.delete"]
    assert command.permission == "workspace:edit"
    with pytest.raises(PermissionError):
        command.handler(scope="active", workspaceId=owner, jobId=record["id"], context=context)
    assert not command.handler(scope="active", workspaceId=unrelated, jobId=record["id"], context=context)
    assert queue.get(owner, record["id"]) == record

    app.commands["workspace.activate"].handler(scope="active", workspaceId=owner, context=context)
    assert command.handler(scope="active", workspaceId=owner, jobId=record["id"], context=context)
    assert queue.get(owner, record["id"]) is None


def test_workspace_watch_reports_an_external_file_change(tmp_path):
    watcher = WorkspaceWatch()
    changed = Event()
    watcher.watch("local", tmp_path, changed.set)
    try:
        (tmp_path / "from-explorer.txt").write_text("external", encoding="utf-8")
        assert changed.wait(5)
    finally:
        watcher.forget("local")
