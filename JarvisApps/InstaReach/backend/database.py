"""
InstaReach – SQLite database setup using raw sqlite3
No ORM dependency conflicts
"""
import sqlite3
import os
from pathlib import Path

DB_PATH = Path(__file__).parent / "data" / "instareach.db"
DB_PATH.parent.mkdir(parents=True, exist_ok=True)


def get_conn():
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    conn = get_conn()
    c = conn.cursor()

    c.executescript("""
    CREATE TABLE IF NOT EXISTS accounts (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        username    TEXT UNIQUE NOT NULL,
        password    TEXT NOT NULL,
        two_fa      TEXT,
        proxy       TEXT,
        status      TEXT DEFAULT 'disconnected',
        followers   INTEGER DEFAULT 0,
        dms_sent    INTEGER DEFAULT 0,
        session_data TEXT,
        created_at  TEXT DEFAULT (datetime('now'))
    );

    CREATE TABLE IF NOT EXISTS target_lists (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        name        TEXT NOT NULL,
        description TEXT,
        count       INTEGER DEFAULT 0,
        created_at  TEXT DEFAULT (datetime('now'))
    );

    CREATE TABLE IF NOT EXISTS targets (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        list_id     INTEGER REFERENCES target_lists(id) ON DELETE CASCADE,
        username    TEXT NOT NULL,
        messaged    INTEGER DEFAULT 0,
        replied     INTEGER DEFAULT 0,
        created_at  TEXT DEFAULT (datetime('now')),
        UNIQUE(list_id, username)
    );

    CREATE TABLE IF NOT EXISTS templates (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        name        TEXT NOT NULL,
        body        TEXT NOT NULL,
        created_at  TEXT DEFAULT (datetime('now'))
    );

    CREATE TABLE IF NOT EXISTS links (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        label       TEXT NOT NULL,
        original    TEXT NOT NULL,
        short_code  TEXT UNIQUE NOT NULL,
        clicks      INTEGER DEFAULT 0,
        utm_source  TEXT,
        utm_medium  TEXT,
        utm_campaign TEXT,
        utm_content TEXT,
        created_at  TEXT DEFAULT (datetime('now'))
    );

    CREATE TABLE IF NOT EXISTS campaigns (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        name        TEXT NOT NULL,
        account_id  INTEGER REFERENCES accounts(id),
        list_id     INTEGER REFERENCES target_lists(id),
        template_id INTEGER REFERENCES templates(id),
        link_id     INTEGER,
        status      TEXT DEFAULT 'draft',
        rate_per_hour INTEGER DEFAULT 20,
        sent        INTEGER DEFAULT 0,
        total       INTEGER DEFAULT 0,
        clicks      INTEGER DEFAULT 0,
        replies     INTEGER DEFAULT 0,
        scheduled_at TEXT,
        started_at  TEXT,
        finished_at TEXT,
        created_at  TEXT DEFAULT (datetime('now'))
    );

    CREATE TABLE IF NOT EXISTS dm_logs (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        campaign_id INTEGER REFERENCES campaigns(id),
        account_id  INTEGER REFERENCES accounts(id),
        target_user TEXT NOT NULL,
        message     TEXT,
        status      TEXT DEFAULT 'pending',
        error       TEXT,
        sent_at     TEXT DEFAULT (datetime('now'))
    );

    CREATE TABLE IF NOT EXISTS click_logs (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        link_id     INTEGER REFERENCES links(id),
        short_code  TEXT,
        ip          TEXT,
        user_agent  TEXT,
        clicked_at  TEXT DEFAULT (datetime('now'))
    );
    """)

    # Seed demo data if empty
    row = c.execute("SELECT COUNT(*) as n FROM templates").fetchone()
    if row["n"] == 0:
        c.executescript("""
        INSERT INTO templates(name, body) VALUES
            ('Product Launch', 'Hey {{username}} 👋\n\nWanted to share something BIG with you: {{link}}\n\nWould love to know what you think! 🙌'),
            ('Flash Sale', 'Hi {{username}}! ⚡\n\nQuick heads-up — flash sale is LIVE: {{link}}\nEnds in 24hrs, grab it before it''s gone! 🔥'),
            ('Exclusive Offer', 'Hey {{username}}! 🎁\n\nYou''ve been selected for an exclusive offer: {{link}}\nOnly for our top followers 💎');

        INSERT INTO target_lists(name, description, count) VALUES
            ('My Followers', 'People who follow me', 0),
            ('Test List', 'Small test batch', 0);
        """)

    conn.commit()
    conn.close()
    print(f"[OK] Database ready at {DB_PATH}")
