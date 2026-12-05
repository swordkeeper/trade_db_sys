"""SQLite 连接与 schema 管理。"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS market_ticks (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol        TEXT    NOT NULL,
    price         TEXT    NOT NULL,
    volume        INTEGER NOT NULL,
    captured_at   TEXT    NOT NULL,
    source        TEXT    NOT NULL,
    meta          TEXT    NOT NULL DEFAULT '{}',
    UNIQUE (symbol, captured_at, source)
);
CREATE INDEX IF NOT EXISTS idx_market_ticks_symbol ON market_ticks(symbol);
CREATE INDEX IF NOT EXISTS idx_market_ticks_captured ON market_ticks(captured_at);

CREATE TABLE IF NOT EXISTS job_runs (
    run_id            TEXT PRIMARY KEY,
    job_name          TEXT NOT NULL,
    status            TEXT NOT NULL,
    started_at        TEXT NOT NULL,
    finished_at       TEXT,
    records_processed INTEGER NOT NULL DEFAULT 0,
    message           TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_job_runs_name_started ON job_runs(job_name, started_at);
"""


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        return connection

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        connection = self.connect()
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.transaction() as connection:
            connection.executescript(SCHEMA)
