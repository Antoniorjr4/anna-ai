"""Persistência em SQLite: itens do radar, eventos, peças, transições e chamadas de LLM."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .config import settings

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS items (
    id            INTEGER PRIMARY KEY,
    source_key    TEXT NOT NULL,
    domain        TEXT NOT NULL,          -- domínio registrável do artigo (não do agregador)
    tier          INTEGER NOT NULL,       -- 1 primária · 2 apuração própria · 3 agregador/rumor
    pillar_hint   TEXT,
    url           TEXT NOT NULL,
    canonical_url TEXT NOT NULL UNIQUE,
    title         TEXT NOT NULL,
    summary       TEXT,
    lang          TEXT,
    published_at  TEXT NOT NULL,          -- ISO UTC
    fetched_at    TEXT NOT NULL,
    traction      REAL DEFAULT 0,         -- pontos HN / sinal de tração
    title_key     TEXT NOT NULL           -- tokens normalizados p/ dedup
);
CREATE INDEX IF NOT EXISTS idx_items_published ON items(published_at);

CREATE TABLE IF NOT EXISTS events (
    id          INTEGER PRIMARY KEY,
    batch_date  TEXT NOT NULL,
    title       TEXT NOT NULL,
    pillar      TEXT NOT NULL,
    score       REAL NOT NULL,
    item_ids    TEXT NOT NULL,            -- JSON
    domains     TEXT NOT NULL,            -- JSON
    status      TEXT NOT NULL,            -- candidate|verified|quarantined|planned|scripted
    factcheck   TEXT,                     -- JSON (claims + evidências verificadas)
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_batch ON events(batch_date, status);

CREATE TABLE IF NOT EXISTS pieces (
    id          INTEGER PRIMARY KEY,
    batch_date  TEXT NOT NULL,
    slot        TEXT NOT NULL,
    format      TEXT NOT NULL,
    event_id    INTEGER REFERENCES events(id),
    pillar      TEXT NOT NULL,
    status      TEXT NOT NULL,            -- planned|scripted|lint_failed|...
    script      TEXT,                     -- JSON
    lint        TEXT,                     -- JSON
    attempts    INTEGER DEFAULT 0,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    UNIQUE(batch_date, slot)
);

CREATE TABLE IF NOT EXISTS transitions (
    id        INTEGER PRIMARY KEY,
    entity    TEXT NOT NULL,
    entity_id INTEGER NOT NULL,
    from_state TEXT,
    to_state  TEXT NOT NULL,
    actor     TEXT NOT NULL,
    reason    TEXT,
    at        TEXT NOT NULL
);

-- Fase 4: revisão no Telegram, publicação e métricas
CREATE TABLE IF NOT EXISTS publications (
    id            INTEGER PRIMARY KEY,
    batch_date    TEXT NOT NULL,
    slot          TEXT NOT NULL,
    format        TEXT NOT NULL,
    kind          TEXT NOT NULL,          -- reel | carousel
    pillar        TEXT NOT NULL,
    title         TEXT NOT NULL,
    status        TEXT NOT NULL,          -- review|approved|awaiting_feedback|regenerating|publishing|published|manual_pending|manual_done|discarded|expired|failed|skipped_warmup
    scheduled_at  TEXT NOT NULL,          -- ISO com fuso (horário do slot)
    media_dir     TEXT NOT NULL,
    piece_file    TEXT NOT NULL,
    caption       TEXT NOT NULL,
    feedback      TEXT,
    tg_message_ids TEXT DEFAULT '[]',     -- JSON
    container_id  TEXT,
    media_id      TEXT,
    permalink     TEXT,
    r2_keys       TEXT DEFAULT '[]',      -- JSON
    error         TEXT,
    approved_at   TEXT,
    published_at  TEXT,
    updated_at    TEXT NOT NULL,
    UNIQUE(batch_date, slot)
);

CREATE TABLE IF NOT EXISTS metrics (
    id          INTEGER PRIMARY KEY,
    publication_id INTEGER NOT NULL REFERENCES publications(id),
    media_id    TEXT NOT NULL,
    label       TEXT NOT NULL,            -- 24h | 72h
    data        TEXT NOT NULL,            -- JSON {views, reach, likes, comments, saved, shares, ...}
    taken_at    TEXT NOT NULL,
    UNIQUE(publication_id, label)
);

CREATE TABLE IF NOT EXISTS kv (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS llm_calls (
    id          INTEGER PRIMARY KEY,
    purpose     TEXT NOT NULL,
    model       TEXT,
    ok          INTEGER NOT NULL,
    duration_ms INTEGER,
    error       TEXT,
    at          TEXT NOT NULL
);
"""


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def connect(path: Path | None = None) -> sqlite3.Connection:
    path = path or settings.db_path
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn


_ADDED_COLUMNS = {"events": {"track": "TEXT NOT NULL DEFAULT 'noticia'", "kind": "TEXT NOT NULL DEFAULT ''"},  # noticia | curiosidade
                  "publications": {"piece_json": "TEXT", "media_urls": "TEXT", "fb_video_id": "TEXT"}}


def _migrate(conn: sqlite3.Connection) -> None:
    """Colunas novas em bancos já existentes (o estado da nuvem vem de execuções anteriores)."""
    for table, cols in _ADDED_COLUMNS.items():
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        for col, typ in cols.items():
            if col not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
    conn.commit()


@contextmanager
def session(path: Path | None = None) -> Iterator[sqlite3.Connection]:
    conn = connect(path)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def log_transition(conn: sqlite3.Connection, entity: str, entity_id: int, from_state: str | None,
                   to_state: str, actor: str = "system", reason: str | None = None) -> None:
    conn.execute(
        "INSERT INTO transitions(entity, entity_id, from_state, to_state, actor, reason, at) VALUES (?,?,?,?,?,?,?)",
        (entity, entity_id, from_state, to_state, actor, reason, utcnow()),
    )


def set_event_status(conn: sqlite3.Connection, event_id: int, status: str, reason: str | None = None,
                     factcheck: dict[str, Any] | None = None) -> None:
    row = conn.execute("SELECT status FROM events WHERE id=?", (event_id,)).fetchone()
    old = row["status"] if row else None
    if factcheck is not None:
        conn.execute("UPDATE events SET status=?, factcheck=?, updated_at=? WHERE id=?",
                     (status, json.dumps(factcheck, ensure_ascii=False), utcnow(), event_id))
    else:
        conn.execute("UPDATE events SET status=?, updated_at=? WHERE id=?", (status, utcnow(), event_id))
    log_transition(conn, "event", event_id, old, status, reason=reason)


def kv_get(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def kv_set(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute("INSERT INTO kv(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
    conn.commit()
