from pathlib import Path
from threading import Lock, Timer


class WorkspaceWatch:
    """Coalesce operating-system notifications and let the catalog rescan."""

    def __init__(self):
        self._lock = Lock()
        self._observer = None
        self._watches = {}
        self._timers = {}

    def watch(self, workspace_id, root: Path, notify):
        from watchdog.events import FileSystemEventHandler
        from watchdog.observers import Observer

        with self._lock:
            old = self._watches.get(workspace_id)
            if old and old[0] == root and any(
                emitter.watch == old[1] and emitter.is_alive() for emitter in self._observer.emitters
            ):
                return
            self._forget(workspace_id)
            if self._observer is None:
                self._observer = Observer()
                self._observer.start()

            manager = self

            class Changes(FileSystemEventHandler):
                def on_any_event(self, event):
                    if event.event_type not in {"created", "deleted", "modified", "moved"}:
                        return
                    paths = [event.src_path, event.dest_path]
                    if not any(manager._relevant(root, path) for path in paths if path):
                        return
                    manager._enqueue(workspace_id, notify)

            watch = self._observer.schedule(Changes(), str(root), recursive=True)
            self._watches[workspace_id] = (root, watch)

    @staticmethod
    def _relevant(root, path):
        candidate = Path(path)
        if not candidate.is_relative_to(root):
            return False
        relative = candidate.relative_to(root)
        return not any(part.casefold() in {".tagfile", ".ts"} for part in relative.parts)

    def _enqueue(self, workspace_id, notify):
        if not self._lock.acquire(blocking=False):
            return
        try:
            if workspace_id not in self._watches:
                return
            previous = self._timers.get(workspace_id)
            if previous is not None:
                previous.cancel()
            timer = Timer(0.25, notify)
            timer.daemon = True
            self._timers[workspace_id] = timer
            timer.start()
        finally:
            self._lock.release()

    def _forget(self, workspace_id):
        if current := self._watches.pop(workspace_id, None):
            self._observer.unschedule(current[1])
        if timer := self._timers.pop(workspace_id, None):
            timer.cancel()

    def forget(self, workspace_id):
        with self._lock:
            self._forget(workspace_id)
