"""
InstaAPI - database.py
SQLite database for keyword trigger automation
"""
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent / "data" / "instaapi.db"
DB_PATH.parent.mkdir(parents=True, exist_ok=True)


def get_conn():
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    conn = get_conn()
    conn.executescript("""
    -- Instagram account / app credentials
    CREATE TABLE IF NOT EXISTS config (
        key   TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );

    -- Keyword triggers: if someone comments this keyword -> send this DM
    CREATE TABLE IF NOT EXISTS triggers (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        keyword       TEXT NOT NULL,
        match_type    TEXT DEFAULT 'contains',   -- 'contains' | 'exact' | 'startswith'
        dm_message    TEXT NOT NULL,
        active        INTEGER DEFAULT 1,
        post_filter   TEXT DEFAULT '',            -- optional: specific post ID to watch
        created_at    TEXT DEFAULT (datetime('now'))
    );

    -- Every comment received from webhook
    CREATE TABLE IF NOT EXISTS comments (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        comment_id      TEXT UNIQUE,
        post_id         TEXT,
        commenter_ig_id TEXT,
        commenter_name  TEXT,
        comment_text    TEXT,
        triggered       INTEGER DEFAULT 0,  -- did it trigger a DM?
        received_at     TEXT DEFAULT (datetime('now'))
    );

    -- Every DM sent
    CREATE TABLE IF NOT EXISTS dm_logs (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        trigger_id      INTEGER REFERENCES triggers(id),
        comment_id      TEXT,
        recipient_ig_id TEXT,
        recipient_name  TEXT,
        message_sent    TEXT,
        status          TEXT DEFAULT 'pending',  -- sent | failed
        error           TEXT,
        ig_message_id   TEXT,
        sent_at         TEXT DEFAULT (datetime('now'))
    );
    """)
    conn.commit()
    conn.close()
    print("[DB] Database ready at", DB_PATH)


# ── Config helpers ─────────────────────────────
def get_config() -> dict:
    conn = get_conn()
    rows = conn.execute("SELECT key, value FROM config").fetchall()
    conn.close()
    return {r["key"]: r["value"] for r in rows}


def set_config(data: dict):
    conn = get_conn()
    for k, v in data.items():
        conn.execute("INSERT OR REPLACE INTO config(key,value) VALUES(?,?)", (k, v))
    conn.commit()
    conn.close()
