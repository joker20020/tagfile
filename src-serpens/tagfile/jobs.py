from concurrent.futures import CancelledError, ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from threading import Event, RLock
from uuid import UUID, uuid4

from .workspace.records import read_json, write_json


class Jobs:
    def __init__(self, device_dir: Path):
        self.directory = device_dir / "jobs"
        self._lock = RLock()
        self._running = {}
        self._executor = ThreadPoolExecutor(max_workers=3, thread_name_prefix="tagfile-job")
        for path in self.directory.glob("*.json"):
            job = read_json(path)
            if job["status"] in {"queued", "running"}:
                self._write({**job, "status": "interrupted"})

    def _path(self, job_id):
        return self.directory / f"{UUID(job_id)}.json"

    def _write(self, job):
        write_json(self._path(job["id"]), job)

    def get(self, workspace_id, job_id):
        with self._lock:
            path = self._path(job_id)
            if path.exists():
                job = read_json(path)
                if job["workspaceId"] == workspace_id:
                    return job
        return None

    def list(self, workspace_id):
        with self._lock:
            jobs = [read_json(path) for path in self.directory.glob("*.json")]
        return sorted(
            (job for job in jobs if job["workspaceId"] == workspace_id),
            key=lambda job: job["created"], reverse=True,
        )[:100]

    def submit(self, workspace_id, kind, work, *, notify=None):
        from time import time
        job = {"id": str(uuid4()), "workspaceId": workspace_id, "kind": kind, "status": "queued",
               "completed": 0, "total": 0, "created": time()}
        cancellation = Event()
        with self._lock:
            if len(self._running) >= 32:
                raise RuntimeError("后台任务队列已满")
            self._write(job)
            self._running[job["id"]] = (workspace_id, cancellation)

        def update(**values):
            with self._lock:
                job.update(values)
                self._write(job)
                snapshot = deepcopy(job)
            if notify:
                notify(snapshot)

        def progress(completed=0, total=0):
            if cancellation.is_set():
                raise CancelledError
            update(completed=completed, total=total)

        def execute():
            try:
                progress()
                update(status="running")
                result = work(progress)
            except CancelledError:
                update(status="cancelled")
            except Exception as error:
                update(status="failed", error=str(error))
            else:
                update(status="completed", result=result)
            finally:
                with self._lock:
                    self._running.pop(job["id"], None)

        initial = deepcopy(job)
        self._executor.submit(execute)
        return initial

    def cancel(self, workspace_id, job_id):
        with self._lock:
            running = self._running.get(job_id)
            if running and running[0] == workspace_id:
                running[1].set()
        return self.get(workspace_id, job_id)

    def delete(self, workspace_id, job_id):
        with self._lock:
            job = self.get(workspace_id, job_id)
            if not job or job["status"] not in {"completed", "failed", "cancelled", "interrupted"}:
                return False
            self._path(job_id).unlink()
            return True

    def cancel_workspace(self, workspace_id):
        with self._lock:
            for owner, cancellation in self._running.values():
                if owner == workspace_id:
                    cancellation.set()
