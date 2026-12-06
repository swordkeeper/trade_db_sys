"""catalog.db：元数据、分区索引、水位、操作审计。

只存"小数据"和"去哪找数据"的索引，不存行情本体。
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence

from .schema import CATALOG_SCHEMA


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


class CatalogDB:
    def __init__(self, path: Path) -> None:
        self.path = path

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA busy_timeout = 30000")
        connection.execute("PRAGMA foreign_keys = ON")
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
            connection.executescript(CATALOG_SCHEMA)

    # ---- 标的（小数据）----

    def upsert_instrument(self, symbol: str, **fields: Any) -> None:
        symbol = symbol.strip().upper()
        allowed = {
            "name",
            "exchange",
            "market",
            "currency",
            "lot_size",
            "tick_size",
            "status",
            "meta",
        }
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"未知标的字段: {sorted(unknown)}")
        with self.transaction() as connection:
            existing = connection.execute(
                "SELECT symbol FROM instruments WHERE symbol = ?", (symbol,)
            ).fetchone()
            meta = fields.get("meta")
            if isinstance(meta, Mapping):
                meta = json.dumps(dict(meta), ensure_ascii=False)
            if existing is None:
                connection.execute(
                    """
                    INSERT INTO instruments
                        (symbol, name, exchange, market, currency, lot_size,
                         tick_size, status, meta, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        symbol,
                        fields.get("name", ""),
                        fields.get("exchange", ""),
                        fields.get("market", ""),
                        fields.get("currency", ""),
                        int(fields.get("lot_size", 1)),
                        float(fields.get("tick_size", 0)),
                        fields.get("status", "ACTIVE"),
                        meta or "{}",
                        _utcnow(),
                    ),
                )
            else:
                assignments: list[str] = []
                values: list[Any] = []
                for key, value in fields.items():
                    assignments.append(f"{key} = ?")
                    values.append(value if key != "meta" else (meta or "{}"))
                assignments.append("updated_at = ?")
                values.append(_utcnow())
                values.append(symbol)
                connection.execute(
                    f"UPDATE instruments SET {', '.join(assignments)} WHERE symbol = ?",
                    values,
                )

    def get_instrument(self, symbol: str) -> dict[str, Any] | None:
        with self.transaction() as connection:
            row = connection.execute(
                "SELECT * FROM instruments WHERE symbol = ?", (symbol.strip().upper(),)
            ).fetchone()
        return dict(row) if row is not None else None

    def list_instruments(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.transaction() as connection:
            rows = connection.execute(
                "SELECT * FROM instruments ORDER BY symbol LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]

    # ---- 分区索引 ----

    def add_partition(self, entry: Mapping[str, Any]) -> None:
        required = {
            "dataset",
            "symbol",
            "interval",
            "date",
            "part",
            "path",
            "rows",
            "bytes",
            "min_ts_us",
            "max_ts_us",
        }
        missing = required - set(entry)
        if missing:
            raise ValueError(f"分区登记缺字段: {sorted(missing)}")
        with self.transaction() as connection:
            connection.execute(
                """
                INSERT OR REPLACE INTO partitions
                    (dataset, symbol, interval, date, part, path, rows, bytes,
                     min_ts_us, max_ts_us, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry["dataset"],
                    entry["symbol"],
                    entry["interval"],
                    entry["date"],
                    int(entry["part"]),
                    str(entry["path"]),
                    int(entry["rows"]),
                    int(entry["bytes"]),
                    int(entry["min_ts_us"]),
                    int(entry["max_ts_us"]),
                    _utcnow(),
                ),
            )

    def list_partitions(
        self,
        dataset: str | None = None,
        symbol: str | None = None,
        interval: str | None = None,
        start_ts_us: int | None = None,
        end_ts_us: int | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        values: list[Any] = []
        if dataset:
            clauses.append("dataset = ?")
            values.append(dataset)
        if symbol:
            clauses.append("symbol = ?")
            values.append(symbol.strip().upper())
        if interval:
            clauses.append("interval = ?")
            values.append(interval)
        if start_ts_us is not None:
            clauses.append("max_ts_us >= ?")
            values.append(int(start_ts_us))
        if end_ts_us is not None:
            clauses.append("min_ts_us <= ?")
            values.append(int(end_ts_us))
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self.transaction() as connection:
            rows = connection.execute(
                f"SELECT * FROM partitions {where} ORDER BY date, part", values
            ).fetchall()
        return [dict(row) for row in rows]

    # ---- 日期→股票反查索引（双维快查）----

    def upsert_bar_date_index(
        self, interval: str, trade_date: str, symbol: str, ts_us: int
    ) -> None:
        """登记一根 K 线的身份到日期反查表（不含 OHLCV）。"""
        with self.transaction() as connection:
            connection.execute(
                """
                INSERT INTO bar_date_index (interval, trade_date, symbol, ts_us)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(interval, trade_date, symbol) DO UPDATE SET
                    ts_us = excluded.ts_us
                """,
                (interval, trade_date, symbol.strip().upper(), int(ts_us)),
            )

    def list_bar_date_index(
        self,
        interval: str,
        start_ts_us: int | None = None,
        end_ts_us: int | None = None,
    ) -> list[dict[str, Any]]:
        """按 interval + 时间范围取命中的 (trade_date, symbol, ts_us) 清单。"""
        clauses = ["interval = ?"]
        values: list[Any] = [interval]
        if start_ts_us is not None:
            clauses.append("ts_us >= ?")
            values.append(int(start_ts_us))
        if end_ts_us is not None:
            clauses.append("ts_us < ?")
            values.append(int(end_ts_us))
        where = " AND ".join(clauses)
        with self.transaction() as connection:
            rows = connection.execute(
                f"SELECT interval, trade_date, symbol, ts_us FROM bar_date_index "
                f"WHERE {where} ORDER BY ts_us, symbol",
                values,
            ).fetchall()
        return [dict(row) for row in rows]

    def symbols_by_date(self, interval: str, trade_date: str) -> list[str]:
        """某日有 K 线的股票清单（日期反查的最简形式）。"""
        with self.transaction() as connection:
            rows = connection.execute(
                "SELECT symbol FROM bar_date_index WHERE interval = ? AND trade_date = ? "
                "ORDER BY symbol",
                (interval, trade_date),
            ).fetchall()
        return [row["symbol"] for row in rows]

    def delete_partition(self, partition_id: int) -> None:
        with self.transaction() as connection:
            connection.execute("DELETE FROM partitions WHERE id = ?", (partition_id,))

    def remove_partitions(self, dataset: str, symbol: str, interval: str) -> int:
        with self.transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM partitions WHERE dataset = ? AND symbol = ? AND interval = ?",
                (dataset, symbol.strip().upper(), interval),
            )
            return cursor.rowcount

    # ---- 水位 ----

    def get_watermark(self, dataset: str, symbol: str, interval: str) -> dict[str, Any] | None:
        with self.transaction() as connection:
            row = connection.execute(
                """
                SELECT * FROM ingest_watermark
                WHERE dataset = ? AND symbol = ? AND interval = ?
                """,
                (dataset, symbol.strip().upper(), interval),
            ).fetchone()
        return dict(row) if row is not None else None

    def advance_watermark(
        self, dataset: str, symbol: str, interval: str, last_ts_us: int, written: int = 0
    ) -> None:
        with self.transaction() as connection:
            connection.execute(
                """
                INSERT INTO ingest_watermark
                    (dataset, symbol, interval, last_ts_us, total_written, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(dataset, symbol, interval) DO UPDATE SET
                    last_ts_us = MAX(last_ts_us, excluded.last_ts_us),
                    total_written = ingest_watermark.total_written + excluded.total_written,
                    updated_at = excluded.updated_at
                """,
                (
                    dataset,
                    symbol.strip().upper(),
                    interval,
                    int(last_ts_us),
                    int(written),
                    _utcnow(),
                ),
            )

    # ---- 审计 ----

    def record_event(self, action: str, detail: Mapping[str, Any] | None = None) -> None:
        with self.transaction() as connection:
            connection.execute(
                "INSERT INTO store_events (at, action, detail) VALUES (?, ?, ?)",
                (
                    _utcnow(),
                    action,
                    json.dumps(dict(detail or {}), ensure_ascii=False, default=str),
                ),
            )

    def recent_events(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.transaction() as connection:
            rows = connection.execute(
                "SELECT * FROM store_events ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]

    def counts(self) -> dict[str, int]:
        with self.transaction() as connection:
            result = {}
            for table in ("instruments", "partitions", "ingest_watermark", "store_events"):
                row = connection.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()
                result[table] = int(row["n"])
            row = connection.execute(
                "SELECT COALESCE(SUM(rows), 0) AS n, COALESCE(SUM(bytes), 0) AS b "
                "FROM partitions"
            ).fetchone()
            result["archived_rows"] = int(row["n"])
            result["archived_bytes"] = int(row["b"])
        return result

    def all_symbols(self, dataset: str | None = None) -> Sequence[str]:
        with self.transaction() as connection:
            if dataset:
                rows = connection.execute(
                    "SELECT DISTINCT symbol FROM partitions WHERE dataset = ? ORDER BY symbol",
                    (dataset,),
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT DISTINCT symbol FROM partitions ORDER BY symbol"
                ).fetchall()
        return [row["symbol"] for row in rows]
