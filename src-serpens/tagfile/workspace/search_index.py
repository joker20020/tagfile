"""Portable workspace search projection. Never use a cached row as a file capability."""

from contextlib import closing
import logging
import os
import sqlite3
from stat import S_ISDIR
from threading import RLock, Thread
from time import monotonic, time_ns

from ..catalog.search import _date_match
from ..platform import usn
from .index_rules import IndexRules
from . import index_storage
from .index_status import validate_index_path
from .mount import is_utf8_path


_SCHEMA = index_storage.TABLES + index_storage.VIEWS + """
CREATE TABLE IF NOT EXISTS search_dirs (
    path TEXT PRIMARY KEY, modified INTEGER NOT NULL, sidecar INTEGER NOT NULL,
    stamp INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS search_state (id INTEGER PRIMARY KEY, completed INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS workspace (id TEXT PRIMARY KEY, version INTEGER NOT NULL);
"""

# Volume-specific hints travel with a physical drive. Replica.apply_sync never
# imports another volume's references or cursor through logical synchronization.
_USN_SCHEMA = """
CREATE TABLE IF NOT EXISTS usn_dirs (
    path TEXT PRIMARY KEY REFERENCES search_dirs(path) ON DELETE CASCADE,
    ref TEXT NOT NULL, sidecar_ref TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS usn_parent ON usn_dirs(ref);
CREATE INDEX IF NOT EXISTS usn_sidecar ON usn_dirs(sidecar_ref) WHERE sidecar_ref<>'';
CREATE TABLE IF NOT EXISTS usn_cursor (
    id INTEGER PRIMARY KEY, volume TEXT NOT NULL, root TEXT NOT NULL,
    journal TEXT NOT NULL, position INTEGER NOT NULL
);
"""


class _IncompatibleIndex(ValueError):
    pass


def _scope(directory):
    # Half-open range for all descendants. Wildcards in real folder names are literal.
    return (directory + "/", directory + "0")


def _filters(directory, tokens, fields, *, compact=False):
    parts, args, alternatives = [], [], []
    if directory:
        parts.append("(parent=? OR (parent >= ? AND parent < ?))")
        args.extend((directory, *_scope(directory)))
    for token in tokens:
        if token.startswith("|") and len(token) > 1:
            alternatives.append(token[1:])
        elif token.startswith(("+", "-")) and len(token) > 1:
            operator = "IN" if token[0] == "+" else "NOT IN"
            parts.append(f"item_id {operator} (SELECT item_id FROM search_attrs WHERE kind='tag' AND value=?)")
            args.append(token[1:])
        elif token in ("untagged", "tag:untagged"):
            parts.append("item_id NOT IN (SELECT item_id FROM search_attrs WHERE kind='tag')")
        elif ":" in token:
            name, _, value = token.partition(":")
            if name == "date":
                parts.append("item_id IN (SELECT item_id FROM search_attrs WHERE kind='tag' AND date_match(value, ?))")
                args.append(value)
            elif name == "type" and value == "folder":
                parts.append("folder=1")
            elif name == "type":
                suffix = "." + value.lstrip(".")
                column = "folded_name" if compact else "folded"
                parts.append(f"substr({column}, -length(?))=?")
                args.extend((suffix, suffix))
            else:
                keys = ["field:" + name]
                for definition in fields:
                    if definition["name"].casefold() == name:
                        keys.extend("field:" + alias.casefold() for alias in
                                    [definition["id"], *definition.get("aliases", [])])
                marks = ",".join("?" for _ in keys)
                parts.append(f"item_id IN (SELECT item_id FROM search_attrs WHERE kind IN ({marks}) AND value=?)")
                args.extend((*keys, value))
        elif compact:
            # A plain token cannot span a path separator or the space before metadata.
            parts.append("(parent_id IN (SELECT id FROM search_paths WHERE instr(folded,?)) "
                         "OR instr(folded_name,?) OR instr(extra,?))")
            args.extend((token, token, token))
        else:
            parts.append("instr(folded || ' ' || extra, ?) > 0")
            args.append(token)
    if alternatives:
        marks = ",".join("?" for _ in alternatives)
        parts.append(f"item_id IN (SELECT item_id FROM search_attrs WHERE kind='tag' AND value IN ({marks}))")
        args.extend(alternatives)
    return " AND ".join(parts) or "1", args


class SearchIndex:
    def __init__(self, store):
        self.store = store
        self.rules = IndexRules.load(store)
        self._maintenance = RLock()
        # An upgrade may take seconds. Opening a database must not block browsing unrelated files.
        self._opening = RLock()
        self.started = False
        self.indexing = False
        self.failed = False
        self.notify = None
        self.scan_job = None
        self.virtual_entries = None

    @property
    def rebuilding(self):
        job = self.scan_job
        return job is not None and job["status"] in {"queued", "running"}

    def queue_rebuild(self, jobs, virtual_entries, rules=None):
        return self._queue(jobs, "scan", lambda progress: self.rebuild(progress, virtual_entries=virtual_entries), rules)

    def queue_compact(self, jobs):
        return self._queue(jobs, "index.compact", self.compact)

    def compact(self, progress):
        with self._maintenance:
            path = self.store.index_path
            self.store._internal
            validate_index_path(path)
            before = path.stat().st_size
            with closing(self.connect(compacting=True)) as db:
                last = monotonic()
                interrupted = None

                def check():
                    nonlocal last, interrupted
                    if monotonic() - last >= 0.5:
                        try:
                            self.store._internal
                            progress()
                            last = monotonic()
                        except Exception as exc:
                            interrupted = exc
                            return 1
                    return 0

                db.set_progress_handler(check, 10000)
                try:
                    with db:
                        index_storage.prune_paths(db)
                    db.execute("VACUUM")
                except sqlite3.OperationalError:
                    if interrupted:
                        raise interrupted
                    raise
            after = path.stat().st_size
            return {"before": before, "after": after, "reclaimed": max(0, before - after)}

    def _queue(self, jobs, kind, work, rules=None):
        """Only one maintenance job may run per workspace."""
        def track(job):
            with self.store._lock:
                self.scan_job = job
                if job["status"] == "failed" and kind == "scan":
                    self.failed = True
            if job["status"] in {"completed", "failed", "cancelled"} and self.notify and not self.store._released:
                try:
                    self.notify()
                except Exception:
                    logging.getLogger(__name__).exception("Index notification failed")

        with self.store._lock:
            self.store._internal
            if self.rebuilding and rules is None and self.scan_job["kind"] == kind:
                return self.scan_job
            if self.indexing or self.rebuilding:
                raise RuntimeError("索引正在更新，请稍后再试。")
            previous = self.rules
            if rules is not None:
                rules.save(self.store)
                self.rules = rules
            try:
                self.scan_job = jobs.submit(self.store.workspace_id, kind, work, notify=track)
            except Exception:
                if rules is not None:
                    self.rules = previous
                    previous.save(self.store)
                raise
            return self.scan_job

    @staticmethod
    def fingerprint(folder):
        info = folder.stat()
        if not S_ISDIR(info.st_mode):
            raise NotADirectoryError(folder)
        modified, ref = info.st_mtime_ns, str(info.st_ino)
        sidecars = folder / ".ts"
        try:
            if sidecars.is_symlink() or sidecars.is_junction():
                return modified, 0, ref, ""
            sidecar = sidecars.stat()
            return modified, sidecar.st_mtime_ns, ref, str(sidecar.st_ino)
        except OSError:
            return modified, 0, ref, ""

    def _open(self, *, compacting=False):
        db = sqlite3.connect(self.store.index_path)
        try:
            db.execute("PRAGMA trusted_schema = OFF")
            db.execute("PRAGMA foreign_keys = ON")
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='workspace'").fetchone():
                with db:
                    db.executescript("BEGIN IMMEDIATE; " + _SCHEMA)
                    db.execute("INSERT OR IGNORE INTO workspace VALUES(?,2)", (self.store.workspace_id,))
                    db.execute("INSERT OR IGNORE INTO search_state VALUES(3,?)", (self.rules.signature,))
            identity = db.execute("SELECT id,version FROM workspace").fetchall()
            if identity == [(self.store.workspace_id, 1)]:
                index_storage.upgrade(db, self.store.workspace_id, vacuum=not compacting)
            elif identity != [(self.store.workspace_id, 2)]:
                raise _IncompatibleIndex("搜索索引与当前工作空间或版本不匹配")
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='usn_cursor'").fetchone():
                db.executescript(_USN_SCHEMA)
            db.execute("CREATE TABLE IF NOT EXISTS search_labels (value TEXT PRIMARY KEY, title TEXT NOT NULL)")
            return db
        except Exception:
            db.close()
            raise

    def connect(self, *, compacting=False):
        with self._opening:
            self.store._internal
            path = self.store.index_path
            validate_index_path(path)
            if compacting:
                # Compaction must never replace an unreadable index with an empty one.
                return self._open(compacting=True)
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

    def _current_rules(self, db):
        return db.execute("SELECT completed FROM search_state WHERE id=3").fetchone() == (self.rules.signature,)

    def complete(self):
        with closing(self.connect()) as db:
            return self._current_rules(db) and db.execute("SELECT 1 FROM search_state WHERE id=1").fetchone() is not None

    def _visible(self, db, column):
        # Old rows can remain until the end of a background rebuild. Restrict
        # queries during that transition, without slowing down normal searches.
        if self._current_rules(db):
            return "1"
        db.create_function("excluded", 1, self.rules.excludes)
        return f"NOT excluded({column})"

    def directory_tags(self, directory, recursive):
        if self.rules.excludes(directory):
            return []
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            # For a folder, use the path-first primary key. Unary + keeps
            # SQLite from walking all workspace tags in search_filter order.
            kind = "v.kind" if recursive and not directory else "+v.kind"
            where = [f"{kind}='tag'", self._visible(db, "v.path")]
            args = []
            if not recursive:
                where.append("v.parent=?")
                args.append(directory)
            elif directory:
                where.append("v.path>=? AND v.path<?")
                args.extend(_scope(directory))
            rows = db.execute(f"""
                SELECT coalesce(l.title,v.value), count(*) AS uses
                FROM (SELECT f.path,f.parent,a.kind,a.value FROM search_attrs a
                      JOIN search_files f ON a.item_id=f.item_id) v LEFT JOIN search_labels l ON l.value=v.value
                WHERE {" AND ".join(where)}
                GROUP BY v.value ORDER BY uses DESC,v.value
            """, args)
            return [{"title": title, "count": count} for title, count in rows]

    def write(self, rows, *, stamp=None, remove=(), directories=None, resume=None):
        with self.store._lock, closing(self.connect()) as db, db:
            if resume:
                resume.publish(db, stamp)
            self._write(db, rows, stamp or time_ns(), remove, directories)

    def _write(self, db, rows, stamp, remove=(), directories=None):
        if directories:
            directories = {p: data for p, data in directories.items() if not self.rules.excludes(p)}
        before = db.total_changes
        for path in remove:
            index_storage.remove_tree(db, path, stamp)
        parents = {}
        if directories:
            db.executemany("""
                INSERT INTO search_dirs VALUES(?,?,?,?) ON CONFLICT(path) DO UPDATE SET
                modified=excluded.modified,sidecar=excluded.sidecar,stamp=excluded.stamp WHERE stamp<=excluded.stamp
            """, ((path, *value[:2], stamp) for path, value in directories.items()))
            db.executemany("""
                INSERT OR REPLACE INTO usn_dirs
                SELECT path,?,? FROM search_dirs WHERE path=? AND stamp=?
            """, ((value[2], value[3], path, stamp) for path, value in directories.items()))
        for row in rows:
            path = row["path"]
            if self.rules.excludes(path):
                continue
            tags = row.get("tags", ())
            fields = row.get("fields", {})
            extra = " ".join([*tags, *(str(v) for v in fields.values()), row.get("description", "")]).casefold()
            # A metadata edit made after a background scan began wins over that snapshot.
            parent, _, name = path.rpartition("/")
            if parent not in parents:
                parents[parent] = index_storage.parent_id(db, parent)
            updated = db.execute("""
                INSERT INTO search_items(parent_id,name,folded_name,folder,extra,stamp) VALUES(?,?,?,?,?,?)
                ON CONFLICT(parent_id,name) DO UPDATE SET folder=excluded.folder,
                    extra=excluded.extra, stamp=excluded.stamp WHERE stamp<=excluded.stamp
                RETURNING id
            """, (parents[parent], name, name.casefold(), row["directory"], extra, stamp)).fetchone()
            if not updated:
                continue
            item_id = updated[0]
            db.execute("DELETE FROM search_attrs WHERE item_id=?", (item_id,))
            if tags or fields:
                if tags:
                    db.executemany("INSERT OR IGNORE INTO search_labels VALUES(?,?)",
                                   ((tag.casefold(), tag) for tag in tags))
                values = [(item_id, "tag", tag.casefold()) for tag in tags]
                values.extend((item_id, "field:" + key.casefold(), str(value).casefold())
                              for key, value in fields.items())
                db.executemany("INSERT OR IGNORE INTO search_attrs VALUES(?,?,?)", values)
        if db.total_changes != before and (rows or remove):
            # Row 1 is the completed scan marker. Row 2 includes incremental edits
            # and deliberately excludes cursor-only writes and status reads.
            db.execute("INSERT OR REPLACE INTO search_state VALUES(2,?)", (time_ns(),))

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

    def find(self, directory, tokens, count, check, *, offset=0, fields=(), virtual=(), direct=False):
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
            visibility = self._visible(db, "path")
            compact = (not directory and not direct and not virtual and visibility == "1"
                       and all("/" not in token and " " not in token for token in tokens))
            where, args = _filters(directory, tokens, fields, compact=compact)
            where += " AND " + visibility
            if direct:
                where += " AND parent=?"
                args.append(directory)
            try:
                if virtual:
                    # Local download policy is authoritative for placeholders. The caller
                    # merges these once, including evictions made since the last sync.
                    db.execute("CREATE TEMP TABLE pending(path TEXT PRIMARY KEY) WITHOUT ROWID")
                    db.executemany("INSERT OR IGNORE INTO pending VALUES(?)", ((row["path"],) for row in virtual))
                    where += " AND path NOT IN (SELECT path FROM pending)"
                # Keep only integer hits for this query. Counting and paging must observe
                # the same snapshot without doing a second full substring scan.
                source = ("(SELECT id AS item_id,parent_id,folded_name,extra,folder FROM search_items)"
                          if compact else "search_files")
                db.execute("CREATE TEMP TABLE hits(id INTEGER PRIMARY KEY)")
                total = db.execute(f"INSERT INTO hits SELECT item_id FROM {source} WHERE {where}", args).rowcount
                if offset >= total:
                    return total, []
                paths = db.execute("""SELECT path FROM search_files WHERE item_id IN (SELECT id FROM hits)
                                      ORDER BY folder DESC, folded, path LIMIT ? OFFSET ?""",
                                   (count, offset)).fetchall()
            except sqlite3.OperationalError:
                check()
                raise
        return total, [row[0] for row in paths]

    def start(self, notify, virtual_entries=None):
        """One reconciliation per attachment, while the previous index remains searchable."""
        with self.store._lock:
            self.notify = notify
            self.virtual_entries = virtual_entries
            if self.started:
                return
            self.started = True
            if self.rebuilding and self.scan_job["kind"] == "scan":
                return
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

    @staticmethod
    def _save_cursor(db, cursor):
        if cursor is None:
            db.execute("DELETE FROM usn_cursor")
        else:
            db.execute("INSERT OR REPLACE INTO usn_cursor VALUES(1,?,?,?,?)",
                       (cursor.volume, cursor.root, cursor.journal, cursor.position))

    @staticmethod
    def _directories(db, parents):
        query = """
            SELECT d.path,d.modified,d.sidecar,u.ref,u.sidecar_ref,d.stamp
            FROM search_dirs d LEFT JOIN usn_dirs u ON d.path=u.path
        """
        if parents is None:
            return {path: tuple(row) for path, *row in db.execute(query)}
        # Resolve only known workspace directories. Names and records belonging
        # to other parts of this volume never become paths in Tagfile.
        known = {}
        refs = list(parents)
        for offset in range(0, len(refs), 400):
            group = refs[offset:offset + 400]
            marks = ",".join("?" for _ in group)
            sql = query + f""" WHERE d.path IN (
                SELECT path FROM usn_dirs WHERE ref IN ({marks})
                UNION SELECT path FROM usn_dirs WHERE sidecar_ref<>'' AND sidecar_ref IN ({marks})
            )"""
            known.update((path, tuple(row)) for path, *row in db.execute(sql, group * 2))
        return known

    @staticmethod
    def _sidecars_changed(folder, stamp):
        # On a volume without a journal an in-place JSON edit need not touch
        # the .ts directory timestamp. Limit this check to actual sidecar folders.
        with os.scandir(folder / ".ts") as files:
            return any(item.name.casefold().endswith(".json") and
                       item.stat(follow_symlinks=False).st_mtime_ns > stamp for item in files)

    def reconcile(self):
        """Prefer journal deltas. An absent or invalid cursor requires a portable baseline."""
        with self._maintenance:
            # Upgrade a complete 0.3.9 index using its root rows, without a full disk walk.
            # A changed custom policy still needs a rebuild to restore previously omitted paths.
            with closing(self.connect()) as db, db:
                if (not db.execute("SELECT 1 FROM search_state WHERE id=3").fetchone()
                        and db.execute("SELECT 1 FROM search_state WHERE id=1").fetchone()
                        and self.rules.signature == IndexRules().signature):
                    roots = [p for p, in db.execute("SELECT path FROM search_files WHERE parent=''")
                             if self.rules.excludes(p)]
                    self._write(db, [], time_ns(), remove=roots)
                    db.execute("INSERT OR REPLACE INTO search_state VALUES(3,?)", (self.rules.signature,))
            if not self.complete():
                return self.rebuild()
            with closing(self.connect()) as db:
                if not db.execute("SELECT 1 FROM search_dirs WHERE path=''").fetchone():
                    return self.rebuild()
                saved = db.execute("SELECT volume,root,journal,position FROM usn_cursor WHERE id=1").fetchone()
            previous = usn.Cursor(*saved) if saved and isinstance(saved[3], int) else None
            cursor, parents = usn.read_changes(self.store.root, previous, cancelled=lambda: self.store._released)
            if self.store._released:
                return
            with closing(self.connect()) as db:
                known = self._directories(db, parents)
            # A missing mapping after an upgrade must be filled even when mtimes match.
            mappings = {}
            for relative, prior in known.items():
                if self.store._released:
                    return
                if self.rules.excludes(relative):
                    continue
                try:
                    folder = self.store._resolve(relative)
                    current = self.fingerprint(folder)
                    dirty = parents is not None or current[:2] != prior[:2]
                    if not dirty and current[1]:
                        try:
                            dirty = self._sidecars_changed(folder, prior[4])
                        except OSError:
                            dirty = True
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
                    cursor = None
                    continue
                if dirty:
                    if not self._refresh_directory(relative, folder, current, prior):
                        cursor = None
                elif current[2:] != prior[2:4]:
                    mappings[relative] = current
                    if len(mappings) == 512:
                        self.write([], directories=mappings)
                        mappings.clear()
            if mappings:
                self.write([], directories=mappings)
            # Advance only after all affected rows are durable. Interrupted work
            # is safe to replay from the previous position on the next attachment.
            if cursor != previous:
                with self.store._lock, closing(self.connect()) as db, db:
                    self._save_cursor(db, cursor)
            self.failed = False

    def _refresh_directory(self, relative, folder, current, prior):
        stamp = time_ns()
        snapshot = self.store.listing_snapshot()
        with closing(self.connect()) as db:
            previous = {path: (directory, ref) for path, directory, ref in db.execute("""
                SELECT f.path,f.folder,u.ref FROM search_files f LEFT JOIN usn_dirs u ON f.path=u.path
                WHERE f.parent=?
            """, (relative,))}
        batch, new_dirs = [], []
        try:
            for row in self.store._walk(folder, snapshot, False, lambda: None, indexing=True):
                path = row["path"]
                was_folder, old_ref = previous.pop(path, (False, None))
                if row["directory"]:
                    if not was_folder or (old_ref and str((self.store.root / path).stat().st_ino) != old_ref):
                        new_dirs.append(path)
                elif was_folder:
                    self.write([], stamp=stamp, remove=[path])
                batch.append(row)
                if len(batch) == 512:
                    self.write(batch, stamp=stamp)
                    batch.clear()
        except OSError:
            return False
        if relative and (current[1] or prior[1]):
            batch.append(self.store._entry(folder, snapshot.metadata, snapshot=snapshot))
        self.write(batch, stamp=stamp, remove=previous)
        for path in new_dirs:
            self._refresh_tree(path, stamp)
        self.write([], stamp=stamp, directories={relative: current})
        return True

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
                if self.rules.excludes(path):
                    continue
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
            if initial and not existing and not self.rebuilding:
                db.execute("INSERT OR REPLACE INTO search_state VALUES(3,?)", (self.rules.signature,))
            if (not self.rebuilding and self._current_rules(db)
                    and not db.execute("SELECT 1 FROM search_state WHERE id=4").fetchone()):
                db.execute("INSERT OR REPLACE INTO search_state VALUES(1,?)", (stamp,))

    def rebuild(self, progress=None, *, virtual_entries=None):
        with self._maintenance:
            stamp = time_ns()
            cursor, _ = usn.read_changes(self.store.root)
            # A disk walk cannot see metadata-only files from selective sync.
            virtual_entries = virtual_entries or self.virtual_entries
            pending = virtual_entries(self.store.workspace_id) if virtual_entries else ()
            with self.store._lock, closing(self.connect()) as db, db:
                checkpoint = dict(db.execute("SELECT id,completed FROM search_state WHERE id IN (4,5)"))
                since = checkpoint.get(4) if checkpoint.get(5) == self.rules.signature else None
                db.execute("CREATE TABLE IF NOT EXISTS search_runs(stamp INTEGER PRIMARY KEY)")
                db.execute("DELETE FROM search_state WHERE id=1")
                if not since:
                    db.execute("DELETE FROM search_runs")
                db.execute("INSERT INTO search_runs VALUES(?)", (stamp,))
                db.executemany("INSERT OR REPLACE INTO search_state VALUES(?,?)",
                               [(4, since or stamp), (5, self.rules.signature)])
                if pending:
                    self._write(db, pending, stamp)
            if since:
                with closing(self.connect()) as db:
                    result = self.store.index_tree("", stamp, progress, resume=index_storage.Resume(db, since))
            else:
                result = self.store.index_tree("", stamp, progress)
            with self.store._lock, closing(self.connect()) as db, db:
                self.store._internal
                db.execute("DELETE FROM search_items WHERE stamp<?", (stamp,))
                db.execute("DELETE FROM search_dirs WHERE stamp<?", (stamp,))
                index_storage.prune_paths(db)
                db.execute("DELETE FROM search_state WHERE id IN (4,5)")
                db.execute("DELETE FROM search_runs")
                db.execute("INSERT OR REPLACE INTO search_state VALUES(1,?)", (stamp,))
                db.execute("INSERT OR REPLACE INTO search_state VALUES(2,?)", (time_ns(),))
                db.execute("INSERT OR REPLACE INTO search_state VALUES(3,?)", (self.rules.signature,))
                db.execute("DELETE FROM search_labels WHERE NOT EXISTS (SELECT 1 FROM search_attrs "
                           "WHERE kind='tag' AND search_attrs.value=search_labels.value)")
                self._save_cursor(db, cursor)
            self.failed = False
            return result

    def refresh(self, paths):
        """Reconcile only the affected files and newly arrived directory subtrees."""
        with self._maintenance:
            stamp = time_ns()
            snapshot = self.store.listing_snapshot(refresh=True)
            changed, removed, folders = [], [], []
            for relative, subtree in paths.items():
                # Watch notifications bypass the directory walker, including on deletion.
                if not is_utf8_path(relative) or self.rules.excludes(relative):
                    continue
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
                self._refresh_tree(relative, stamp)

    def _refresh_tree(self, relative, stamp):
        if self.rules.excludes(relative):
            return
        self.store.index_tree(relative, stamp)
        with self.store._lock, closing(self.connect()) as db, db:
            index_storage.remove_tree(db, relative, stamp, descendants_only=True)
