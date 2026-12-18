"""Read-only summaries for registered workspaces, including unopened ones."""

from contextlib import closing
from functools import lru_cache
import sqlite3
from stat import S_ISREG

from ..platform import usn


def validate_index_path(path):
    for suffix in ("", "-journal", "-wal", "-shm"):
        candidate = path.with_name(path.name + suffix)
        try:
            info = candidate.lstat()
        except FileNotFoundError:
            continue
        if not S_ISREG(info.st_mode) or info.st_nlink > 1 or candidate.is_junction():
            raise ValueError("工作空间索引已被重定向")


@lru_cache(maxsize=128)
def _read(path, workspace_id, device, inode, modified, size):
    # File identity, size and mtime invalidate the cache. Never retain an open
    # connection, which would keep removable volumes busy between refreshes.
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.2)) as db:
        db.execute("PRAGMA trusted_schema = OFF")
        db.execute("BEGIN")
        identity = db.execute("SELECT id,version FROM workspace LIMIT 2").fetchall()
        if identity not in ([(workspace_id, 1)], [(workspace_id, 2)]):
            raise ValueError("索引标识或版本不匹配")
        table = "search_items" if identity[0][1] == 2 else "search_files"
        count = db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        state = dict(db.execute("SELECT id,completed FROM search_state WHERE id IN (1,2,4)"))
        updated = state.get(2, modified if count or 1 in state else None)
        saved = None
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='usn_cursor'").fetchone():
            saved = db.execute("SELECT volume,root,journal,position FROM usn_cursor WHERE id=1").fetchone()
        cursor = usn.Cursor(*saved) if saved and isinstance(saved[3], int) else None
        return count, updated, 1 in state, cursor, 4 in state


def index_status(workspace, search=None):
    result = {"workspaceId": workspace.id, "state": "offline", "count": None, "bytes": None,
              "updatedAt": None, "usn": None, "job": None}
    if not workspace.available:
        return result

    path = workspace.root / ".tagfile" / "search.sqlite3"
    cursor = None
    try:
        validate_index_path(path)
        if not path.exists():
            result.update(state="missing", count=0, bytes=0)
        else:
            info = path.stat()
            result["bytes"] = info.st_size
            count, updated, complete, cursor, resumable = _read(
                path, workspace.id, info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size,
            )
            result.update(state="ready" if complete else "partial", count=count, resumable=resumable,
                          updatedAt=updated // 1_000_000 if isinstance(updated, int) else None)
    except (OSError, ValueError, sqlite3.Error):
        result["state"] = "error"
    result["usn"] = usn.status(workspace.root, cursor)
    if search is not None:
        job = search.scan_job
        if job:
            result["job"] = {key: job[key] for key in ("id", "kind", "status", "completed")}
            result["job"]["reclaimed"] = job.get("result", {}).get("reclaimed", 0)
            result["job"]["skippedNames"] = job.get("result", {}).get("skippedNames", 0)
        if job and job["status"] in {"queued", "running"}:
            result["state"] = ("compacting" if job["kind"] == "index.compact" else
                               "queued" if job["status"] == "queued" else "rebuilding")
        elif search.indexing:
            result["state"] = "updating"
        elif search.failed:
            result["state"] = "failed"
    return result
