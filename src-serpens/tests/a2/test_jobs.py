from threading import Event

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
    queue.cancel("files", job["id"])
    release.set()
    assert settled.wait(5)
    assert queue.get("files", job["id"])["status"] == "cancelled"


def test_workspace_watch_reports_an_external_file_change(tmp_path):
    watcher = WorkspaceWatch()
    changed = Event()
    watcher.watch("local", tmp_path, changed.set)
    try:
        (tmp_path / "from-explorer.txt").write_text("external", encoding="utf-8")
        assert changed.wait(5)
    finally:
        watcher.forget("local")
