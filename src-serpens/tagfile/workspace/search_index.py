"""Device-local, disposable search projection. Never use a cached row as a file capability."""

from contextlib import closing
import logging
import sqlite3
from threading import Lock, Thread
from time import time_ns

from ..catalog.search import _date_match


_SCHEMA = """
CREATE TABLE IF NOT EXISTS search_files (
    path TEXT PRIMARY KEY, folded TEXT NOT NULL, folder INTEGER NOT NULL,
    extra TEXT NOT NULL, stamp INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS search_order ON search_files(folder DESC, folded, path);
CREATE TABLE IF NOT EXISTS search_values (
    path TEXT NOT NULL REFERENCES search_files(path) ON DELETE CASCADE,
    kind TEXT NOT NULL, value TEXT NOT NULL,
    PRIMARY KEY(path, kind, value)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS search_filter ON search_values(kind, value, path);
CREATE TABLE IF NOT EXISTS search_state (id INTEGER PRIMARY KEY, completed INTEGER NOT NULL);
"""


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
        self._maintenance = Lock()
        self.started = False
        self.indexing = False
        self.failed = False
        self.notify = None

    def connect(self):
        db = self.store._connect()
        db.execute("PRAGMA foreign_keys = ON")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='search_state'").fetchone():
            db.executescript(_SCHEMA)
        return db

    def complete(self):
        with closing(self.connect()) as db:
            return db.execute("SELECT 1 FROM search_state WHERE id=1").fetchone() is not None

    def write(self, rows, *, stamp=None, remove=()):
        stamp = stamp or time_ns()
        with self.store._lock, closing(self.connect()) as db, db:
            self.store._internal
            for path in remove:
                db.execute("DELETE FROM search_files WHERE path=? OR (path>=? AND path<?)", (path, *_scope(path)))
            for row in rows:
                path = row["path"]
                tags = row.get("tags", ())
                fields = row.get("fields", {})
                extra = " ".join([*tags, *(str(v) for v in fields.values()), row.get("description", "")]).casefold()
                # A metadata edit made after a background scan began wins over that snapshot.
                updated = db.execute("""
                    INSERT INTO search_files VALUES(?,?,?,?,?)
                    ON CONFLICT(path) DO UPDATE SET folded=excluded.folded, folder=excluded.folder,
                        extra=excluded.extra, stamp=excluded.stamp WHERE stamp<=excluded.stamp
                """, (path, path.casefold(), row["directory"], extra, stamp))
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
        except sqlite3.Error:
            # A rebuildable local index must not make a committed tag edit appear to fail.
            self.failed = True
            logging.getLogger(__name__).exception("Failed to update the local search index")

    def find(self, directory, tokens, count, check, *, offset=0, fields=()):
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
                self.rebuild()
            except Exception:
                if not self.store._released:
                    self.failed = True
                    logging.getLogger(__name__).exception("Background index reconciliation failed")
            finally:
                self.indexing = False
                if not self.store._released:
                    notify()

        Thread(target=build, daemon=True, name="tagfile-search-index").start()

    def rebuild(self, progress=None):
        with self._maintenance:
            stamp = time_ns()
            total = self.store.index_tree("", stamp, progress)
            with self.store._lock, closing(self.connect()) as db, db:
                self.store._internal
                db.execute("DELETE FROM search_files WHERE stamp<?", (stamp,))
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
                    db.execute("DELETE FROM search_files WHERE path>=? AND path<? AND stamp<?",
                               (*_scope(relative), stamp))
