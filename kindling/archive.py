"""The family archive: SQLite with a full-text index.

Entries are anything a family wants to keep: stories, recipes, traditions,
skills and how-tos, family history, letters and people. Ember fills in the
structure (title, kind, people, era, tags); the original words are kept as-is.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from pathlib import Path

from . import config

KINDS = ["story", "recipe", "tradition", "skill", "history", "letter", "person", "other"]

# One shared connection for the whole server. Request threads come and go, so
# a connection per thread would leak; a lock serializes access instead.
_db_lock = threading.RLock()
_state = {"conn": None, "path": None}


def _locked(fn):
    def wrapper(*args, **kwargs):
        with _db_lock:
            return fn(*args, **kwargs)
    wrapper.__name__, wrapper.__doc__ = fn.__name__, fn.__doc__
    return wrapper

SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    told_by TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    kind TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    era TEXT NOT NULL DEFAULT '',
    original_text TEXT NOT NULL DEFAULT '',
    transcription TEXT NOT NULL DEFAULT '',
    places TEXT NOT NULL DEFAULT '[]',
    tags TEXT NOT NULL DEFAULT '[]',
    follow_up TEXT NOT NULL DEFAULT '[]',
    images TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS people (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    name_key TEXT NOT NULL UNIQUE,
    relation TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS entry_people (
    entry_id INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
    person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
    role TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (entry_id, person_id)
);
CREATE VIRTUAL TABLE IF NOT EXISTS entries_fts USING fts5(
    title, summary, body, people, tags, era, kind,
    tokenize = 'porter unicode61'
);
"""

STOPWORDS = set("""a an and are as at be by did do does for from had has have how i in is it
its make made me my of on or our the their them they this to was we were what when where
which who whom why will with you your about tell know""".split())


def db_path() -> Path:
    return config.DATA_DIR / "archive.db"


def conn() -> sqlite3.Connection:
    with _db_lock:
        path = str(db_path())
        if _state["conn"] is None or _state["path"] != path:
            if _state["conn"] is not None:
                _state["conn"].close()
            config.DATA_DIR.mkdir(parents=True, exist_ok=True)
            c = sqlite3.connect(path, check_same_thread=False)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA foreign_keys = ON")
            c.executescript(SCHEMA)
            _state["conn"], _state["path"] = c, path
        return _state["conn"]


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def _fts_row(entry_id: int) -> None:
    c = conn()
    e = c.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone()
    names = [r["name"] for r in c.execute(
        "SELECT p.name FROM people p JOIN entry_people ep ON ep.person_id = p.id WHERE ep.entry_id = ?",
        (entry_id,))]
    c.execute("DELETE FROM entries_fts WHERE rowid = ?", (entry_id,))
    c.execute(
        "INSERT INTO entries_fts(rowid, title, summary, body, people, tags, era, kind) VALUES (?,?,?,?,?,?,?,?)",
        (entry_id, e["title"], e["summary"],
         (e["original_text"] + "\n" + e["transcription"]).strip(),
         " ".join(names), " ".join(json.loads(e["tags"])), e["era"], e["kind"]),
    )


@_locked
def add_entry(*, structured: dict, original_text: str, told_by: str, images: list[str]) -> int:
    c = conn()
    kind = structured.get("kind") if structured.get("kind") in KINDS else "other"
    cur = c.execute(
        """INSERT INTO entries (created_at, told_by, title, kind, summary, era, original_text,
           transcription, places, tags, follow_up, images) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            told_by.strip()[:120],
            (structured.get("title") or "Untitled memory")[:200],
            kind,
            structured.get("summary") or "",
            structured.get("era") or "",
            original_text,
            structured.get("transcription") or "",
            json.dumps(structured.get("places") or []),
            json.dumps([t.lower() for t in (structured.get("tags") or [])][:12]),
            json.dumps(structured.get("follow_up_questions") or []),
            json.dumps(images),
        ),
    )
    entry_id = cur.lastrowid
    people = list(structured.get("people") or [])
    if told_by.strip():
        people.append({"name": told_by.strip(), "relation": "", "role": "told by"})
    for p in people:
        name = (p.get("name") or "").strip()
        if not name or not _key(name):
            continue
        k = _key(name)
        row = c.execute("SELECT id, relation FROM people WHERE name_key = ?", (k,)).fetchone()
        if row:
            pid = row["id"]
            if not row["relation"] and p.get("relation"):
                c.execute("UPDATE people SET relation = ? WHERE id = ?", (p["relation"], pid))
        else:
            pid = c.execute("INSERT INTO people (name, name_key, relation) VALUES (?,?,?)",
                            (name, k, p.get("relation") or "")).lastrowid
        c.execute("INSERT OR IGNORE INTO entry_people (entry_id, person_id, role) VALUES (?,?,?)",
                  (entry_id, pid, p.get("role") or "mentioned"))
    _fts_row(entry_id)
    c.commit()
    return entry_id


def _entry_dict(row: sqlite3.Row, full: bool = True) -> dict:
    c = conn()
    people = [dict(r) for r in c.execute(
        """SELECT p.id, p.name, p.relation, ep.role FROM people p
           JOIN entry_people ep ON ep.person_id = p.id WHERE ep.entry_id = ? ORDER BY p.name""",
        (row["id"],))]
    d = {
        "id": row["id"], "created_at": row["created_at"], "told_by": row["told_by"],
        "title": row["title"], "kind": row["kind"], "summary": row["summary"], "era": row["era"],
        "places": json.loads(row["places"]), "tags": json.loads(row["tags"]),
        "people": people, "images": json.loads(row["images"]),
    }
    if full:
        d.update({
            "original_text": row["original_text"],
            "transcription": row["transcription"],
            "follow_up_questions": json.loads(row["follow_up"]),
        })
    return d


@_locked
def append_answer(entry_id: int, question: str, answer: str, media: list[str]) -> dict | None:
    """Add a Campfire Interview answer to a memory and retire the question."""
    c = conn()
    row = c.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone()
    if not row:
        return None
    block = f"Q: {question.strip()}\nA: {answer.strip()}"
    text = (row["original_text"].rstrip() + "\n\n" + block).strip()
    follow = [q for q in json.loads(row["follow_up"]) if q.strip() != question.strip()]
    files = json.loads(row["images"]) + [m for m in media if m]
    c.execute("UPDATE entries SET original_text = ?, follow_up = ?, images = ? WHERE id = ?",
              (text, json.dumps(follow), json.dumps(files), entry_id))
    _fts_row(entry_id)
    c.commit()
    return _entry_dict(c.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone())


@_locked
def attach_voice(entry_id: int, media: str, read_by: str = "") -> dict | None:
    """Add a family member's recording of a memory being read aloud. No AI call."""
    c = conn()
    row = c.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone()
    if not row:
        return None
    files = json.loads(row["images"]) + [media]
    text = row["original_text"]
    who = read_by.strip()[:120]
    if who:
        text = (text.rstrip() + f"\n\n[Read aloud by {who}.]").strip()
    c.execute("UPDATE entries SET images = ?, original_text = ? WHERE id = ?",
              (json.dumps(files), text, entry_id))
    _fts_row(entry_id)
    c.commit()
    return _entry_dict(c.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone())


@_locked
def get_entry(entry_id: int) -> dict | None:
    row = conn().execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone()
    return _entry_dict(row) if row else None


@_locked
def delete_entry(entry_id: int) -> bool:
    c = conn()
    cur = c.execute("DELETE FROM entries WHERE id = ?", (entry_id,))
    c.execute("DELETE FROM entries_fts WHERE rowid = ?", (entry_id,))
    c.execute("DELETE FROM people WHERE id NOT IN (SELECT person_id FROM entry_people)")
    c.commit()
    return cur.rowcount > 0


def fts_query(text: str) -> str:
    words = [w for w in re.findall(r"[\w']+", text.lower()) if w not in STOPWORDS and len(w) > 1]
    words = [w.replace("'", "") for w in words][:12]
    return " OR ".join(f'"{w}"*' for w in words if w)


@_locked
def search(query: str = "", kind: str = "", person_id: int | None = None, limit: int = 50) -> list[dict]:
    c = conn()
    params: list = []
    where = []
    if kind in KINDS:
        where.append("e.kind = ?")
        params.append(kind)
    if person_id:
        where.append("e.id IN (SELECT entry_id FROM entry_people WHERE person_id = ?)")
        params.append(person_id)
    q = fts_query(query) if query else ""
    if q:
        sql = ("SELECT e.*, snippet(entries_fts, 2, '[', ']', '…', 18) AS snip, bm25(entries_fts) AS score "
               "FROM entries_fts JOIN entries e ON e.id = entries_fts.rowid WHERE entries_fts MATCH ?")
        params.insert(0, q)
        if where:
            sql += " AND " + " AND ".join(where)
        sql += " ORDER BY score LIMIT ?"
    else:
        sql = "SELECT e.*, '' AS snip FROM entries e"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY e.id DESC LIMIT ?"
    params.append(limit)
    out = []
    for row in c.execute(sql, params):
        d = _entry_dict(row, full=False)
        d["snippet"] = row["snip"] or row["summary"]
        out.append(d)
    return out


@_locked
def list_people() -> list[dict]:
    return [dict(r) for r in conn().execute(
        """SELECT p.id, p.name, p.relation, COUNT(ep.entry_id) AS entries
           FROM people p LEFT JOIN entry_people ep ON ep.person_id = p.id
           GROUP BY p.id ORDER BY entries DESC, p.name""")]


@_locked
def stats() -> dict:
    c = conn()
    kinds = {r["kind"]: r["n"] for r in c.execute("SELECT kind, COUNT(*) AS n FROM entries GROUP BY kind")}
    return {
        "entries": sum(kinds.values()),
        "people": c.execute("SELECT COUNT(*) FROM people").fetchone()[0],
        "kinds": kinds,
    }
