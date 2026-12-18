import logging
from pathlib import Path
from threading import Lock, Timer


class WorkspaceWatch:
    """Coalesce notifications into per-workspace batches of changed paths."""

    def __init__(self):
        self._lock = Lock()
        # Watchdog dispatches events while holding its own lock. Keep callbacks
        # independent of schedule/unschedule so contention never drops a change.
        self._events = Lock()
        self._observer = None
        self._watches = {}
        self._timers = {}
        self._pending = {}

    def watch(self, workspace_id, root: Path, notify, *, refresh=None, ignore=None):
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
                    if event.event_type == "modified" and event.is_directory:
                        return
                    for raw in (event.src_path, event.dest_path):
                        if not raw:
                            continue
                        path = Path(raw)
                        if ignore and path.is_relative_to(ignore):
                            continue
                        if not path.is_relative_to(root):
                            continue
                        parts = path.relative_to(root).parts
                        lowered = [part.casefold() for part in parts]
                        if not parts or ".tagfile" in lowered:
                            continue
                        subtree = event.event_type != "modified"
                        if ".ts" in lowered:
                            # A TagSpaces sidecar changes the indexed source, not the .ts file.
                            if len(parts) < 2 or lowered[-2] != ".ts" or not lowered[-1].endswith(".json"):
                                continue
                            path = path.parent.parent
                            if lowered[-1] != "tsm.json":
                                path = path / parts[-1][:-5]
                            if path == root:
                                continue
                            subtree = False
                        manager._enqueue(workspace_id, path.relative_to(root).as_posix(), subtree, notify, refresh)

            with self._events:
                self._pending[workspace_id] = {}
            watch = self._observer.schedule(Changes(), str(root), recursive=True)
            self._watches[workspace_id] = (root, watch)

    def _enqueue(self, workspace_id, relative, subtree, notify, refresh):
        with self._events:
            pending = self._pending.get(workspace_id)
            if pending is None:
                return
            pending[relative] = subtree or pending.get(relative, False)
            if workspace_id not in self._timers:
                self._schedule(workspace_id, notify, refresh)

    def _schedule(self, workspace_id, notify, refresh):
        # Bound a burst of thousands of filesystem events to a single active worker.
        def flush():
            with self._events:
                if self._timers.get(workspace_id) is not timer:
                    return
                pending = self._pending[workspace_id]
                self._pending[workspace_id] = {}
            try:
                if refresh:
                    refresh(pending)
                notify()
            except Exception:
                logging.getLogger(__name__).exception("Could not refresh changed files")
            finally:
                with self._events:
                    if self._timers.get(workspace_id) is timer:
                        self._timers.pop(workspace_id)
                        if self._pending.get(workspace_id):
                            self._schedule(workspace_id, notify, refresh)

        timer = Timer(0.35, flush)
        timer.daemon = True
        self._timers[workspace_id] = timer
        timer.start()

    def _forget(self, workspace_id):
        if current := self._watches.pop(workspace_id, None):
            self._observer.unschedule(current[1])
        with self._events:
            self._pending.pop(workspace_id, None)
            if timer := self._timers.pop(workspace_id, None):
                timer.cancel()

    def forget(self, workspace_id):
        with self._lock:
            self._forget(workspace_id)
