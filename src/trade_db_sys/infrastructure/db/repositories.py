"""基于 SQLite 的仓储实现。"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Iterable

from ...domain.entities import JobRunRecord, MarketTick
from .connection import Database


def _iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(value)


class SqliteMarketTickRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def save_many(self, ticks: Iterable[MarketTick]) -> int:
        rows = [
            (
                tick.normalized_symbol(),
                str(tick.price),
                tick.volume,
                _iso(tick.captured_at),
                tick.source,
                json.dumps(dict(tick.meta), ensure_ascii=False),
            )
            for tick in ticks
        ]
        if not rows:
            return 0

        with self._db.transaction() as connection:
            before = connection.total_changes
            connection.executemany(
                """
                INSERT OR IGNORE INTO market_ticks
                    (symbol, price, volume, captured_at, source, meta)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
            return connection.total_changes - before

    def total_count(self) -> int:
        with self._db.transaction() as connection:
            row = connection.execute("SELECT COUNT(*) AS n FROM market_ticks").fetchone()
            return int(row["n"])

    def count_by_symbol(self, symbol: str) -> int:
        with self._db.transaction() as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS n FROM market_ticks WHERE symbol = ?",
                (symbol.strip().upper(),),
            ).fetchone()
            return int(row["n"])

    def counts_by_symbol(self) -> dict[str, int]:
        with self._db.transaction() as connection:
            rows = connection.execute(
                "SELECT symbol, COUNT(*) AS n FROM market_ticks GROUP BY symbol ORDER BY symbol"
            ).fetchall()
            return {row["symbol"]: int(row["n"]) for row in rows}

    def delete_before(self, cutoff: datetime) -> int:
        with self._db.transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM market_ticks WHERE captured_at < ?", (_iso(cutoff),)
            )
            return cursor.rowcount


class SqliteJobRunRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def start(self, job_name: str, run_id: str, started_at: datetime) -> str:
        with self._db.transaction() as connection:
            connection.execute(
                """
                INSERT INTO job_runs (run_id, job_name, status, started_at)
                VALUES (?, ?, 'RUNNING', ?)
                """,
                (run_id, job_name, _iso(started_at)),
            )
        return run_id

    def finish(
        self,
        run_id: str,
        status: str,
        records_processed: int,
        finished_at: datetime,
        message: str = "",
    ) -> None:
        with self._db.transaction() as connection:
            connection.execute(
                """
                UPDATE job_runs
                SET status = ?, finished_at = ?, records_processed = ?, message = ?
                WHERE run_id = ?
                """,
                (status, _iso(finished_at), records_processed, message, run_id),
            )

    def latest(self, job_name: str) -> JobRunRecord | None:
        with self._db.transaction() as connection:
            row = connection.execute(
                """
                SELECT * FROM job_runs
                WHERE job_name = ?
                ORDER BY started_at DESC, rowid DESC
                LIMIT 1
                """,
                (job_name,),
            ).fetchone()
        if row is None:
            return None
        return JobRunRecord(
            run_id=row["run_id"],
            job_name=row["job_name"],
            status=row["status"],
            started_at=_parse(row["started_at"]),
            finished_at=_parse(row["finished_at"]) if row["finished_at"] else None,
            records_processed=int(row["records_processed"]),
            message=row["message"],
        )
