"""The evidence store: every piece of text the graph is built from.

A local SQLite file. A *unit* is one message or one passage, with who wrote it
and when. Graph facts point back to units, so any claim the clone makes can be
traced to the words it came from.
"""
from __future__ import annotations
import hashlib, json, sqlite3
from pathlib import Path
from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources(id TEXT PRIMARY KEY, path TEXT, kind TEXT, mtime INTEGER, bytes INTEGER, collected_at INTEGER);
CREATE TABLE IF NOT EXISTS units(id TEXT PRIMARY KEY, source_id TEXT, kind TEXT, author TEXT, ts TEXT, locator TEXT, text TEXT,
                                 extracted INTEGER DEFAULT 0, held_out INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS units_source ON units(source_id);
CREATE INDEX IF NOT EXISTS units_author ON units(author);
CREATE VIRTUAL TABLE IF NOT EXISTS units_fts USING fts5(id UNINDEXED, text, tokenize='trigram');
CREATE TABLE IF NOT EXISTS answers(id TEXT PRIMARY KEY, question TEXT, answer TEXT, target TEXT, ts TEXT);
"""


class Store:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else config.path("evidence.sqlite")
        self.db = sqlite3.connect(self.path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    # -- writing
    def add_source(self, sid: str, path: str, kind: str, mtime: int, size: int, now: int) -> None:
        self.db.execute("INSERT OR REPLACE INTO sources VALUES(?,?,?,?,?,?)", (sid, path, kind, mtime, size, now))

    def source_is_current(self, sid: str, mtime: int) -> bool:
        r = self.db.execute("SELECT mtime FROM sources WHERE id=?", (sid,)).fetchone()
        return bool(r and r["mtime"] == mtime)

    def drop_source_units(self, sid: str) -> None:
        self.db.execute("DELETE FROM units_fts WHERE id IN (SELECT id FROM units WHERE source_id=?)", (sid,))
        self.db.execute("DELETE FROM units WHERE source_id=?", (sid,))

    def add_unit(self, source_id: str, kind: str, author: str, ts: str, locator: str, text: str) -> str | None:
        text = text.strip()
        if len(text) < 2:
            return None
        uid = hashlib.sha1(f"{source_id}|{locator}|{text[:200]}".encode("utf-8")).hexdigest()[:16]
        cur = self.db.execute("INSERT OR IGNORE INTO units(id,source_id,kind,author,ts,locator,text) VALUES(?,?,?,?,?,?,?)",
                              (uid, source_id, kind, author, ts or "", locator, text))
        if cur.rowcount:
            self.db.execute("INSERT INTO units_fts(id,text) VALUES(?,?)", (uid, text))
        return uid

    def commit(self) -> None:
        self.db.commit()

    # -- reading
    def unit(self, uid: str):
        return self.db.execute("SELECT * FROM units WHERE id=?", (uid,)).fetchone()

    def context_before(self, unit, chars: int = 400) -> str:
        """The end of what someone else said just before this unit, in the same source. Context, not evidence."""
        try:
            r = self.db.execute("SELECT text FROM units WHERE source_id=? AND author!='self' AND rowid<"
                                "(SELECT rowid FROM units WHERE id=?) AND rowid>=(SELECT rowid FROM units WHERE id=?)-2 "
                                "ORDER BY rowid DESC LIMIT 1", (unit["source_id"], unit["id"], unit["id"])).fetchone()
        except sqlite3.Error:
            return ""
        return ("…" + r["text"][-chars:].replace("\n", " ")) if r else ""

    def pending_units(self, author: str | None = "self", limit: int = 100000):
        q = "SELECT * FROM units WHERE extracted=0 AND held_out=0"
        args: list = []
        if author:
            q += " AND author=?"
            args.append(author)
        return self.db.execute(q + " ORDER BY ts, id LIMIT ?", (*args, limit)).fetchall()

    def mark_extracted(self, ids: list[str]) -> None:
        self.db.executemany("UPDATE units SET extracted=1 WHERE id=?", [(i,) for i in ids])

    def search(self, query: str, k: int = 8, author: str | None = None, exclude_held_out: bool = True):
        """Trigram full-text search. Works for languages without spaces between words."""
        terms = [t for t in _terms(query) if len(t) >= 3]
        if not terms:
            return []
        match = " OR ".join('"' + t.replace('"', '""') + '"' for t in terms[:24])
        q = ("SELECT u.*, bm25(units_fts) AS score FROM units_fts JOIN units u ON u.id=units_fts.id "
             "WHERE units_fts MATCH ?")
        args: list = [match]
        if author:
            q += " AND u.author=?"
            args.append(author)
        if exclude_held_out:
            q += " AND u.held_out=0"
        try:
            return self.db.execute(q + " ORDER BY score LIMIT ?", (*args, k)).fetchall()
        except sqlite3.OperationalError:
            return []

    def stats(self) -> dict:
        one = lambda s: self.db.execute(s).fetchone()[0]
        return {"sources": one("SELECT count(*) FROM sources"), "units": one("SELECT count(*) FROM units"),
                "by_author": dict(self.db.execute("SELECT author, count(*) FROM units GROUP BY 1").fetchall()),
                "by_kind": dict(self.db.execute("SELECT kind, count(*) FROM units GROUP BY 1").fetchall()),
                "extracted": one("SELECT count(*) FROM units WHERE extracted=1")}


def _terms(query: str) -> list[str]:
    """Split a query into search terms; long runs without spaces are cut into overlapping pieces."""
    import re
    out: list[str] = []
    for w in re.findall(r"[\w][\w\-\.]*", query, flags=re.UNICODE):
        w = w.strip("._-")
        if not w:
            continue
        out.append(w)
        if len(w) > 4 and not w.isascii():
            out.extend(w[i:i + 3] for i in range(0, len(w) - 2))
    seen, uniq = set(), []
    for t in out:
        if t.lower() not in seen:
            seen.add(t.lower())
            uniq.append(t)
    return uniq
