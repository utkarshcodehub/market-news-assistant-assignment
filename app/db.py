"""SQLite storage. One short-lived connection per operation, WAL mode, parameterised SQL only."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from typing import Iterator, List, Optional

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS companies (
    ticker  TEXT PRIMARY KEY,
    name    TEXT NOT NULL,
    aliases TEXT NOT NULL DEFAULT '[]'          -- JSON list
);

-- Only the highest version of each article id is kept (enforced in upsert_article).
CREATE TABLE IF NOT EXISTS articles (
    id           TEXT PRIMARY KEY,
    version      INTEGER NOT NULL,
    status       TEXT NOT NULL CHECK (status IN ('published', 'withdrawn')),
    headline     TEXT NOT NULL,
    body         TEXT NOT NULL,
    source       TEXT NOT NULL DEFAULT '',
    published_at TEXT NOT NULL,
    content_hash TEXT NOT NULL,                  -- lets later stages cache work per content
    ingested_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_articles_published ON articles (published_at);

-- Cached extraction result per article. context_key changes when the content, the extractor or the
-- company list changes, which is what invalidates the cache. degraded=1 means "model failed, rules
-- were used instead", so the next run retries the model.
CREATE TABLE IF NOT EXISTS article_facts (
    article_id  TEXT PRIMARY KEY,
    context_key TEXT NOT NULL,
    extractor   TEXT NOT NULL,
    degraded    INTEGER NOT NULL DEFAULT 0,
    facts_json  TEXT NOT NULL
);

-- Derived tables: rebuilt from article_facts by app/pipeline.py, never edited by hand.
CREATE TABLE IF NOT EXISTS events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker      TEXT NOT NULL,
    event_type  TEXT NOT NULL,
    status      TEXT NOT NULL,
    value       REAL,
    date        TEXT NOT NULL,
    article_ids TEXT NOT NULL                    -- JSON list
);
CREATE INDEX IF NOT EXISTS idx_events_ticker ON events (ticker);
CREATE TABLE IF NOT EXISTS sentiments (
    article_id TEXT NOT NULL,
    ticker     TEXT NOT NULL,
    sentiment  TEXT NOT NULL,
    quote      TEXT NOT NULL,
    position   INTEGER NOT NULL,                 -- order: oldest article first
    PRIMARY KEY (article_id, ticker)
);
CREATE INDEX IF NOT EXISTS idx_sent_ticker ON sentiments (ticker);

-- A deleted company stays deleted (also across re-ingest) until /reset.
CREATE TABLE IF NOT EXISTS deleted_tickers (ticker TEXT PRIMARY KEY);

CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    state      TEXT NOT NULL,                    -- JSON
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


@contextmanager
def connect(path: Optional[str] = None) -> Iterator[sqlite3.Connection]:
    """Open a connection, commit on success, roll back on error, always close."""
    conn = sqlite3.connect(path or config.DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=30000")
        conn.executescript(SCHEMA)
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def content_hash(headline: str, body: str) -> str:
    return hashlib.sha256((headline + "\n" + body).encode("utf-8")).hexdigest()


def replace_companies(conn: sqlite3.Connection, companies: List[dict]) -> int:
    """The feed's company list is the source of truth, so we mirror it exactly."""
    rows = []
    for company in companies:
        ticker = company.get("ticker")
        name = company.get("name")
        if not isinstance(ticker, str) or not ticker.strip() or not isinstance(name, str) or not name.strip():
            continue
        aliases = [a for a in (company.get("aliases") or []) if isinstance(a, str) and a.strip()]
        rows.append((ticker.strip().upper(), name.strip(), json.dumps(aliases, ensure_ascii=False)))
    conn.execute("DELETE FROM companies")
    conn.executemany("INSERT OR REPLACE INTO companies (ticker, name, aliases) VALUES (?, ?, ?)", rows)
    return len(rows)


def upsert_article(conn: sqlite3.Connection, rec: dict) -> bool:
    """Insert or update by id. HIGHEST VERSION WINS: an equal or lower version changes nothing.

    This single statement is where the rule is enforced, so re-ingesting is idempotent.
    Returns True if the row was inserted or replaced.
    """
    cursor = conn.execute(
        """
        INSERT INTO articles (id, version, status, headline, body, source, published_at, content_hash)
        VALUES (:id, :version, :status, :headline, :body, :source, :published_at, :content_hash)
        ON CONFLICT(id) DO UPDATE SET
            version = excluded.version, status = excluded.status, headline = excluded.headline,
            body = excluded.body, source = excluded.source, published_at = excluded.published_at,
            content_hash = excluded.content_hash, ingested_at = datetime('now')
        WHERE excluded.version > articles.version
        """,
        {**rec, "content_hash": content_hash(rec["headline"], rec["body"])},
    )
    return cursor.rowcount > 0


def count_articles(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]


def get_company(conn: sqlite3.Connection, ticker: str) -> Optional[sqlite3.Row]:
    return conn.execute("SELECT * FROM companies WHERE ticker = ?", (ticker.strip().upper(),)).fetchone()


def reset_all(conn: sqlite3.Connection) -> None:
    """Empty every table that exists. New tables added later are covered automatically."""
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    for table in tables:
        conn.execute('DELETE FROM "%s"' % table.replace('"', '""'))


def all_companies(conn: sqlite3.Connection):
    return conn.execute("SELECT * FROM companies ORDER BY ticker").fetchall()


def deleted_tickers(conn: sqlite3.Connection) -> set:
    return {r[0] for r in conn.execute("SELECT ticker FROM deleted_tickers")}


def load_session(conn: sqlite3.Connection, session_id: str) -> dict:
    row = conn.execute("SELECT state FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
    try:
        return json.loads(row["state"]) if row else {}
    except ValueError:
        return {}


def save_session(conn: sqlite3.Connection, session_id: str, state: dict) -> None:
    conn.execute("INSERT INTO sessions (session_id, state, updated_at) VALUES (?, ?, datetime('now')) "
                 "ON CONFLICT(session_id) DO UPDATE SET state = excluded.state, updated_at = excluded.updated_at",
                 (session_id, json.dumps(state, ensure_ascii=False)))
