"""SQLite store for proposals and reviewer decisions.

Rerun safety: each proposal has a stable key (hash of kind + target + ops).
If a key was already proposed, it is never inserted again, so approved,
rejected or still-pending items are not re-proposed on the next run.
"""
import json
import sqlite3
from datetime import datetime, timezone

DB = "data/bellhaven_sync.db"


def conn():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    c.execute("""CREATE TABLE IF NOT EXISTS proposals (
        key TEXT PRIMARY KEY, kind TEXT, title TEXT, target TEXT,
        evidence TEXT, ops TEXT, before TEXT,
        status TEXT DEFAULT 'pending',  -- pending | approved | rejected | stale | failed
        result TEXT, created_at TEXT, decided_at TEXT)""")
    return c


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")


def add_new(proposals):
    """Insert proposals whose key is not already stored. Returns count added."""
    added = 0
    with conn() as c:
        for p in proposals:
            cur = c.execute(
                "INSERT OR IGNORE INTO proposals (key, kind, title, target, evidence, ops, before, created_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (p["key"], p["kind"], p["title"], p["target"], json.dumps(p["evidence"]),
                 json.dumps(p["ops"]), json.dumps(p["before"]), now()))
            added += cur.rowcount
    return added


def all_rows():
    with conn() as c:
        rows = c.execute("SELECT * FROM proposals ORDER BY status != 'pending', kind, title").fetchall()
    return [dict(r, evidence=json.loads(r["evidence"]), ops=json.loads(r["ops"]),
                 before=json.loads(r["before"])) for r in rows]


def get(key):
    return next((r for r in all_rows() if r["key"] == key), None)


def decide(key, status, result=""):
    with conn() as c:
        c.execute("UPDATE proposals SET status=?, result=?, decided_at=? WHERE key=?",
                  (status, result, now(), key))
