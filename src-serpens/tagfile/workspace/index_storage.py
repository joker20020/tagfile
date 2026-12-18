"""Compact, portable search storage. The v1 projection stays available as read-only views."""

import logging
import sqlite3


TABLES = """
CREATE TABLE search_paths (
    id INTEGER PRIMARY KEY, path TEXT NOT NULL UNIQUE, folded TEXT NOT NULL
);
CREATE TABLE search_items (
    id INTEGER PRIMARY KEY, parent_id INTEGER NOT NULL REFERENCES search_paths(id),
    name TEXT NOT NULL, folded_name TEXT NOT NULL, folder INTEGER NOT NULL,
    extra TEXT NOT NULL, stamp INTEGER NOT NULL, UNIQUE(parent_id,name)
);
CREATE TABLE search_attrs (
    item_id INTEGER NOT NULL REFERENCES search_items(id) ON DELETE CASCADE,
    kind TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY(item_id,kind,value)
) WITHOUT ROWID;
CREATE INDEX search_filter_v2 ON search_attrs(kind,value,item_id);
"""

VIEWS = """
CREATE VIEW search_files AS
SELECT CASE WHEN p.path='' THEN i.name ELSE p.path||'/'||i.name END AS path,
       p.folded||i.folded_name AS folded, i.folder, i.extra, i.stamp, p.path AS parent, i.id AS item_id
FROM search_items i JOIN search_paths p ON p.id=i.parent_id;
CREATE VIEW search_values AS
SELECT f.path, a.kind, a.value FROM search_attrs a JOIN search_files f ON f.item_id=a.item_id;
"""


def _ddl(db, schema):
    # executescript implicitly commits pending work. Keep all DDL in the upgrade transaction.
    for statement in schema.split(";"):
        if statement.strip():
            db.execute(statement)


def upgrade(db, workspace_id, *, vacuum=True):
    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT version FROM workspace WHERE id=?", (workspace_id,)).fetchone() != (1,):
            return
        db.create_function("fold_path", 1, str.casefold)
        _ddl(db, TABLES)
        db.execute("""
            INSERT INTO search_paths(path,folded)
            SELECT parent, CASE WHEN parent='' THEN '' ELSE fold_path(parent)||'/' END
            FROM search_files GROUP BY parent
        """)
        db.execute("""
            INSERT INTO search_items(id,parent_id,name,folded_name,folder,extra,stamp)
            SELECT f.rowid,p.id,substr(f.path,length(p.path)+(p.path<>'')+1),
                   substr(f.folded,length(p.folded)+1),f.folder,f.extra,f.stamp
            FROM search_files f JOIN search_paths p ON p.path=f.parent
        """)
        db.execute("""
            INSERT INTO search_attrs SELECT f.rowid,v.kind,v.value
            FROM search_values v JOIN search_files f ON f.path=v.path
        """)
        for old, new in (("search_files", "search_items"), ("search_values", "search_attrs")):
            if db.execute(f"SELECT count(*) FROM {old}").fetchone() != db.execute(f"SELECT count(*) FROM {new}").fetchone():
                raise ValueError("索引迁移校验失败")
        db.execute("DROP TABLE search_values")
        db.execute("DROP TABLE search_files")
        _ddl(db, VIEWS)
        db.execute("UPDATE workspace SET version=2 WHERE id=?", (workspace_id,))
    if not vacuum:
        return
    # A busy reader or insufficient temporary space should not invalidate the successful upgrade.
    try:
        db.execute("VACUUM")
    except sqlite3.OperationalError:
        logging.getLogger(__name__).warning("Index upgraded. Compaction deferred.", exc_info=True)


def remove_tree(db, path, stamp, *, descendants_only=False):
    parent, _, name = path.rpartition("/")
    if not descendants_only:
        db.execute("""DELETE FROM search_items WHERE parent_id=(SELECT id FROM search_paths WHERE path=?)
                      AND name=? AND stamp<=?""", (parent, name, stamp))
    bounds = (path, path + "/", path + "0", stamp)
    op = "<" if descendants_only else "<="
    db.execute(f"""DELETE FROM search_items WHERE parent_id IN
                   (SELECT id FROM search_paths WHERE path=? OR (path>=? AND path<?)) AND stamp{op}?""", bounds)
    db.execute(f"""DELETE FROM search_dirs WHERE (path=? OR (path>=? AND path<?)) AND stamp{op}?""", bounds)


def prune_paths(db):
    db.execute("DELETE FROM search_paths WHERE NOT EXISTS (SELECT 1 FROM search_items WHERE parent_id=search_paths.id)")


def parent_id(db, path):
    row = db.execute("SELECT id FROM search_paths WHERE path=?", (path,)).fetchone()
    if row:
        return row[0]
    return db.execute("INSERT INTO search_paths(path,folded) VALUES(?,?)",
                      (path, path.casefold() + "/" if path else "")).lastrowid


class Resume:
    """Reuse only directories fully committed since the last matching scan began."""

    def __init__(self, db, since):
        self.db = db
        self.since = since
        self.carry = {}
        self.entries = 0
        self.folders = 0

    def children(self, relative, fingerprint):
        # Sidecars and changes to their contents require a fresh metadata read.
        if fingerprint[1] or fingerprint[2] == "0":
            return None
        prior = self.db.execute("""
            SELECT d.modified,d.sidecar,u.ref,u.sidecar_ref,d.stamp
            FROM search_dirs d JOIN usn_dirs u ON u.path=d.path WHERE d.path=? AND d.stamp>=? AND d.stamp IN (SELECT stamp FROM search_runs)
        """, (relative, self.since)).fetchone()
        if not prior or prior[:4] != fingerprint:
            return None
        names = []
        count = 0
        for name, folder in self.db.execute("""
            SELECT i.name,i.folder FROM search_items i JOIN search_paths p ON p.id=i.parent_id
            WHERE p.path=? AND i.stamp>=?
        """, (relative, prior[4])):
            if folder:
                # Never enqueue arbitrary paths supplied by a portable database.
                if (name.casefold() in {"", ".", "..", ".ts", ".tagfile"}
                        or any(c in name for c in ("/", "\\", ":", "\0"))):
                    return None
                names.append(name)
            count += 1
        self.entries += count
        self.folders += 1
        self.carry[relative] = prior[4]
        return names

    def publish(self, db, stamp):
        db.executemany("""
            UPDATE search_items SET stamp=? WHERE parent_id=(SELECT id FROM search_paths WHERE path=?)
              AND stamp>=? AND stamp<?
        """, ((stamp, path, prior, stamp) for path, prior in self.carry.items()))
        self.carry.clear()
