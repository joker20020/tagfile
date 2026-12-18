"""Portable workspace search projection. Never use a cached row as a file capability."""

from contextlib import closing
import logging
import sqlite3
from stat import S_ISDIR
from threading import RLock, Thread
from time import time_ns

from ..catalog.search import _date_match


_SCHEMA = """
CREATE TABLE IF NOT EXISTS search_files (
    path TEXT PRIMARY KEY, folded TEXT NOT NULL, folder INTEGER NOT NULL,
    extra TEXT NOT NULL, stamp INTEGER NOT NULL, parent TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS search_order ON search_files(folder DESC, folded, path);
CREATE TABLE IF NOT EXISTS search_values (
    path TEXT NOT NULL REFERENCES search_files(path) ON DELETE CASCADE,
    kind TEXT NOT NULL, value TEXT NOT NULL,
    PRIMARY KEY(path, kind, value)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS search_filter ON search_values(kind, value, path);
CREATE INDEX IF NOT EXISTS search_parent ON search_files(parent);
CREATE TABLE IF NOT EXISTS search_dirs (
    path TEXT PRIMARY KEY, modified INTEGER NOT NULL, sidecar INTEGER NOT NULL,
    stamp INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS search_state (id INTEGER PRIMARY KEY, completed INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS workspace (id TEXT PRIMARY KEY, version INTEGER NOT NULL);
"""


class _IncompatibleIndex(ValueError):
    pass


def _scope(directory):
    # Half-open range for all descendants. Wildcards in real folder names are literal.
    return (directory + "/", directory + "0")


def _filters(directory, tokens, fields):
    parts, args, alternatives = [], [], []
    if directory:
        parts.append("path >= ? AND path < ?")
        args.extend(_scope(directory))
    for token in tokens:
        if token.startswith("|") and len(token) > 1:
            alternatives.append(token[1:])
        elif token.startswith(("+", "-")) and len(token) > 1:
            operator = "IN" if token[0] == "+" else "NOT IN"
            parts.append(f"path {operator} (SELECT path FROM search_values WHERE kind='tag' AND value=?)")
            args.append(token[1:])
        elif token in ("untagged", "tag:untagged"):
            parts.append("path NOT IN (SELECT path FROM search_values WHERE kind='tag')")
        elif ":" in token:
            name, _, value = token.partition(":")
            if name == "date":
                parts.append("path IN (SELECT path FROM search_values WHERE kind='tag' AND date_match(value, ?))")
                args.append(value)
            elif name == "type" and value == "folder":
                parts.append("folder=1")
            elif name == "type":
                suffix = "." + value.lstrip(".")
                parts.append("substr(folded, -length(?))=?")
                args.extend((suffix, suffix))
            else:
                keys = ["field:" + name]
                for definition in fields:
                    if definition["name"].casefold() == name:
                        keys.extend("field:" + alias.casefold() for alias in
                                    [definition["id"], *definition.get("aliases", [])])
                marks = ",".join("?" for _ in keys)
                parts.append(f"path IN (SELECT path FROM search_values WHERE kind IN ({marks}) AND value=?)")
                args.extend((*keys, value))
        else:
            parts.append("instr(folded || ' ' || extra, ?) > 0")
            args.append(token)
    if alternatives:
        marks = ",".join("?" for _ in alternatives)
        parts.append(f"path IN (SELECT path FROM search_values WHERE kind='tag' AND value IN ({marks}))")
        args.extend(alternatives)
    return " AND ".join(parts) or "1", args


class SearchIndex:
    def __init__(self, store):
        self.store = store
        self._maintenance = RLock()
        self.started = False
        self.indexing = False
        self.failed = False
        self.notify = None

    @staticmethod
    def fingerprint(folder):
        info = folder.stat()
        if not S_ISDIR(info.st_mode):
            raise NotADirectoryError(folder)
        modified = info.st_mtime_ns
        sidecars = folder / ".ts"
        try:
            if sidecars.is_symlink() or sidecars.is_junction():
                return modified, 0
            return modified, sidecars.stat().st_mtime_ns
        except OSError:
            return modified, 0

    def _open(self):
        db = sqlite3.connect(self.store.index_path)
        try:
            db.execute("PRAGMA trusted_schema = OFF")
            db.execute("PRAGMA foreign_keys = ON")
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='workspace'").fetchone():
                db.executescript(_SCHEMA)
                with db:
                    db.execute("INSERT OR IGNORE INTO workspace VALUES(?,1)", (self.store.workspace_id,))
            if db.execute("SELECT id,version FROM workspace").fetchall() != [(self.store.workspace_id, 1)]:
                raise _IncompatibleIndex("搜索索引与当前工作空间或版本不匹配")
            return db
        except Exception:
            db.close()
            raise

    def connect(self):
        with self.store._lock:
            self.store._internal
            path = self.store.index_path
            for suffix in ("", "-journal", "-wal", "-shm"):
                candidate = path.with_name(path.name + suffix)
                if (candidate.is_symlink() or candidate.is_junction()
                        or candidate.exists() and (not candidate.is_file() or candidate.stat().st_nlink > 1)):
                    raise ValueError("工作空间索引已被重定向")
            try:
                return self._open()
            except _IncompatibleIndex:
                reason = "incompatible"
            except sqlite3.DatabaseError as exc:
                if getattr(exc, "sqlite_errorcode", None) not in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB):
                    raise
                reason = "damaged"
            # Keep damaged data for inspection. Never replace a database on a transient lock error.
            path.rename(path.with_name(f"search-{time_ns()}.{reason}"))
            return self._open()

    def complete(self):
        with closing(self.connect()) as db:
            return db.execute("SELECT 1 FROM search_state WHERE id=1").fetchone() is not None

    def write(self, rows, *, stamp=None, remove=(), directories=None):
        with self.store._lock, closing(self.connect()) as db, db:
            self._write(db, rows, stamp or time_ns(), remove, directories)

    @staticmethod
    def _write(db, rows, stamp, remove=(), directories=None):
        for path in remove:
            for table in ("search_files", "search_dirs"):
                db.execute(f"DELETE FROM {table} WHERE (path=? OR (path>=? AND path<?)) AND stamp<=?",
                           (path, *_scope(path), stamp))
        if directories:
            db.executemany("""
                INSERT INTO search_dirs VALUES(?,?,?,?) ON CONFLICT(path) DO UPDATE SET
                modified=excluded.modified,sidecar=excluded.sidecar,stamp=excluded.stamp WHERE stamp<=excluded.stamp
            """, ((path, *value, stamp) for path, value in directories.items()))
        for row in rows:
            path = row["path"]
            tags = row.get("tags", ())
            fields = row.get("fields", {})
            extra = " ".join([*tags, *(str(v) for v in fields.values()), row.get("description", "")]).casefold()
            # A metadata edit made after a background scan began wins over that snapshot.
            updated = db.execute("""
                INSERT INTO search_files VALUES(?,?,?,?,?,?)
                ON CONFLICT(path) DO UPDATE SET folded=excluded.folded, folder=excluded.folder,
                    extra=excluded.extra, stamp=excluded.stamp WHERE stamp<=excluded.stamp
            """, (path, path.casefold(), row["directory"], extra, stamp, path.rpartition("/")[0]))
            if not updated.rowcount:
                continue
            db.execute("DELETE FROM search_values WHERE path=?", (path,))
            if tags or fields:
                values = [(path, "tag", tag.casefold()) for tag in tags]
                values.extend((path, "field:" + key.casefold(), str(value).casefold())
                              for key, value in fields.items())
                db.executemany("INSERT OR IGNORE INTO search_values VALUES(?,?,?)", values)

    def update(self, row, before=None):
        removed = []
        if before and before["path"] != row["path"]:
            removed.append(before["path"])
        if row.get("deleted"):
            removed.append(row["path"])
        try:
            self.write([] if row.get("deleted") else [row], remove=removed)
        except (sqlite3.Error, OSError, ValueError):
            # A rebuildable local index must not make a committed tag edit appear to fail.
            self.failed = True
            logging.getLogger(__name__).exception("Failed to update the local search index")

    def find(self, directory, tokens, count, check, *, offset=0, fields=(), virtual=()):
        where, args = _filters(directory, tokens, fields)
        with closing(self.connect()) as db, db:
            def cancelled():
                try:
                    check()
                except Exception:
                    return 1
                return 0

            db.set_progress_handler(cancelled, 2048)
            db.create_function("date_match", 2, lambda tag, day: _date_match(tag.upper(), day))
            db.execute("BEGIN")
            try:
                if virtual:
                    # Local download policy is authoritative for placeholders. The caller
                    # merges these once, including evictions made since the last sync.
                    db.execute("CREATE TEMP TABLE pending(path TEXT PRIMARY KEY) WITHOUT ROWID")
                    db.executemany("INSERT OR IGNORE INTO pending VALUES(?)", ((row["path"],) for row in virtual))
                    where += " AND path NOT IN (SELECT path FROM pending)"
                total = db.execute("SELECT count(*) FROM search_files WHERE " + where, args).fetchone()[0]
                paths = db.execute("SELECT path FROM search_files WHERE " + where +
                                   " ORDER BY folder DESC, folded, path LIMIT ? OFFSET ?",
                                   (*args, count, offset)).fetchall()
            except sqlite3.OperationalError:
                check()
                raise
        return total, [row[0] for row in paths]

    def start(self, notify):
        """One reconciliation per attachment, while the previous index remains searchable."""
        with self.store._lock:
            self.notify = notify
            if self.started:
                return
            self.started = True
            self.indexing = True

        def build():
            try:
                self.reconcile()
            except Exception:
                if not self.store._released:
                    self.failed = True
                    logging.getLogger(__name__).exception("Background index reconciliation failed")
            finally:
                self.indexing = False
                if not self.store._released:
                    notify()

        Thread(target=build, daemon=True, name="tagfile-search-index").start()

    def reconcile(self):
        """Check directory timestamps, listing only directories changed while disconnected."""
        with self._maintenance:
            if not self.complete():
                return self.rebuild()
            with closing(self.connect()) as db:
                known = {path: (mtime, sidecar) for path, mtime, sidecar in
                         db.execute("SELECT path,modified,sidecar FROM search_dirs")}
            if "" not in known:
                return self.rebuild()
            for relative, previous in known.items():
                if self.store._released:
                    return
                try:
                    folder = self.store._resolve(relative)
                    current = self.fingerprint(folder)
                except NotADirectoryError:
                    if relative:
                        self.write([], remove=[relative])
                        self.refresh({relative: False})
                    continue
                except (FileNotFoundError, ValueError):
                    if relative:
                        self.write([], remove=[relative])
                    continue
                except OSError:
                    continue
                if previous != current:
                    self._refresh_directory(relative, folder, current, known)
            self.failed = False

    def _refresh_directory(self, relative, folder, current, known):
        stamp = time_ns()
        snapshot = self.store.listing_snapshot()
        with closing(self.connect()) as db:
            previous = {path for path, in db.execute("SELECT path FROM search_files WHERE parent=?", (relative,))}
        batch, new_dirs = [], []
        try:
            for row in self.store._walk(folder, snapshot, False, lambda: None, indexing=True):
                path = row["path"]
                previous.discard(path)
                if row["directory"] and path not in known:
                    new_dirs.append(path)
                batch.append(row)
                if len(batch) == 512:
                    self.write(batch, stamp=stamp)
                    batch.clear()
        except OSError:
            return
        if relative and current[1] != known[relative][1]:
            batch.append(self.store._entry(folder, snapshot.metadata, snapshot=snapshot))
        self.write(batch, stamp=stamp, remove=previous)
        for path in new_dirs:
            self.store.index_tree(path, stamp)
        self.write([], stamp=stamp, directories={relative: current})

    def apply_sync(self, entries, changed, removed):
        """Publish merged signed records as search rows in one transaction, without walking files."""
        with self.store._lock, closing(self.connect()) as db, db:
            stamp = time_ns()
            initial = not db.execute("SELECT 1 FROM search_state WHERE id=1").fetchone()
            existing = {path for path, in db.execute("SELECT path FROM search_files")}
            rows, folders = [], set()
            if initial:
                folders.add("")
            for row in entries:
                if row.get("deleted"):
                    continue
                path = row["path"]
                if initial or path in changed or path not in existing:
                    rows.append(row)
                    folders.add(path.rpartition("/")[0])
                    if row["directory"]:
                        folders.add(path)
            if not initial and not rows and not removed:
                return
            folders.update(path.rpartition("/")[0] for path in removed)
            directories = {}
            for path in folders:
                try:
                    directories[path] = self.fingerprint(self.store._resolve(path))
                except (OSError, ValueError):
                    continue
            self._write(db, rows, stamp, removed, directories)
            db.execute("INSERT OR REPLACE INTO search_state VALUES(1,?)", (stamp,))

    def rebuild(self, progress=None):
        with self._maintenance:
            stamp = time_ns()
            total = self.store.index_tree("", stamp, progress)
            with self.store._lock, closing(self.connect()) as db, db:
                self.store._internal
                db.execute("DELETE FROM search_files WHERE stamp<?", (stamp,))
                db.execute("DELETE FROM search_dirs WHERE stamp<?", (stamp,))
                db.execute("INSERT OR REPLACE INTO search_state VALUES(1,?)", (stamp,))
            self.failed = False
            return {"entries": total}

    def refresh(self, paths):
        """Reconcile only the affected files and newly arrived directory subtrees."""
        with self._maintenance:
            stamp = time_ns()
            snapshot = self.store.listing_snapshot(refresh=True)
            changed, removed, folders = [], [], []
            for relative, subtree in paths.items():
                # A folder move can also emit separate events for every descendant.
                parent = relative.rpartition("/")[0]
                while parent and not paths.get(parent):
                    parent = parent.rpartition("/")[0]
                if not relative or parent:
                    continue
                try:
                    path = self.store._resolve(relative)
                    row = self.store._entry(path, snapshot.metadata, snapshot=snapshot)
                except (OSError, ValueError):
                    removed.append(relative)
                    continue
                changed.append(row)
                if subtree and row["directory"]:
                    folders.append(relative)
                if len(changed) >= 512:
                    self.write(changed, stamp=stamp, remove=removed)
                    changed.clear()
                    removed.clear()
            if changed or removed:
                self.write(changed, stamp=stamp, remove=removed)
            for relative in folders:
                self.store.index_tree(relative, stamp)
                with self.store._lock, closing(self.connect()) as db, db:
                    self.store._internal
                    for table in ("search_files", "search_dirs"):
                        db.execute(f"DELETE FROM {table} WHERE path>=? AND path<? AND stamp<?",
                                   (*_scope(relative), stamp))
