"""hot.db：近期高频写入层（SQLite WAL + upsert 覆盖）。

设计要点：
- bars（每个 K 线级别子库一个 db）：主键 (symbol, ts_us)，重抓时覆盖刷新，
  行里不含 interval——周期由子库决定。这正是「代码+日期唯一定位一根 K 线」。
- ticks（全局 hot.db）：INSERT OR IGNORE，逐笔事件不可变，重复抓取不产生新行
- executemany 批量写，单条写也能扛
- WAL 让读者不阻塞写者
- flush 后可按水位删除已归档数据，热库保持小体积

HotStore 通过传入的 schema 决定建哪张表：BAR_HOT_SCHEMA 或 TICK_HOT_SCHEMA。
"""

from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Sequence

from .schema import BAR_HOT_SCHEMA, TICK_HOT_SCHEMA


def _day_of(ts_us: int) -> str:
    return datetime.fromtimestamp(ts_us / 1_000_000, tz=timezone.utc).strftime("%Y-%m-%d")


class HotStore:
    """一个 SQLite 热库。schema 决定它装 bars 还是 ticks。"""

    def __init__(self, path: Path, schema: str = BAR_HOT_SCHEMA) -> None:
        self.path = path
        self.schema = schema

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA busy_timeout = 30000")
        connection.execute("PRAGMA synchronous = NORMAL")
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
            connection.executescript(self.schema)

    # ---- 高频写入 ----

    def write_bars(self, rows: Iterable[Mapping[str, Any]]) -> int:
        now_us = time.time_ns() // 1_000
        payload = [
            (
                str(row["symbol"]).strip().upper(),
                int(row["ts_us"]),
                float(row["open"]),
                float(row["high"]),
                float(row["low"]),
                float(row["close"]),
                float(row.get("volume", 0)),
                float(row.get("amount", 0)),
                str(row.get("source", "")),
                int(row.get("updated_us") or now_us),
            )
            for row in rows
        ]
        if not payload:
            return 0
        with self.transaction() as connection:
            before = connection.total_changes
            connection.executemany(
                """
                INSERT INTO bars
                    (symbol, ts_us, open, high, low, close,
                     volume, amount, source, updated_us)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(symbol, ts_us) DO UPDATE SET
                    open       = excluded.open,
                    high       = excluded.high,
                    low        = excluded.low,
                    close      = excluded.close,
                    volume     = excluded.volume,
                    amount     = excluded.amount,
                    source     = excluded.source,
                    updated_us = excluded.updated_us
                """,
                payload,
            )
            return connection.total_changes - before

    def write_ticks(self, rows: Iterable[Mapping[str, Any]]) -> int:
        payload = [
            (
                str(row["symbol"]).strip().upper(),
                int(row["ts_us"]),
                float(row["price"]),
                float(row.get("volume", 0)),
                None if row.get("bid") is None else float(row["bid"]),
                None if row.get("ask") is None else float(row["ask"]),
                str(row.get("source", "")),
            )
            for row in rows
        ]
        if not payload:
            return 0
        with self.transaction() as connection:
            before = connection.total_changes
            connection.executemany(
                """
                INSERT OR IGNORE INTO ticks
                    (symbol, ts_us, price, volume, bid, ask, source)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                payload,
            )
            return connection.total_changes - before

    # ---- 读取（供 flush 与查询）----

    def read_rows(
        self,
        dataset: str,
        symbol: str | None = None,
        start_ts_us: int | None = None,
        end_ts_us: int | None = None,
    ) -> list[dict[str, Any]]:
        """读取本库的行。bars 库按 symbol+ts 范围；ticks 库同理。"""
        table = self._table(dataset)
        clauses: list[str] = []
        values: list[Any] = []
        if symbol is not None:
            clauses.append("symbol = ?")
            values.append(symbol.strip().upper())
        if start_ts_us is not None:
            clauses.append("ts_us >= ?")
            values.append(int(start_ts_us))
        if end_ts_us is not None:
            clauses.append("ts_us < ?")
            values.append(int(end_ts_us))
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self.transaction() as connection:
            rows = connection.execute(
                f"SELECT * FROM {table} {where} ORDER BY ts_us, symbol", values
            ).fetchall()
        return [dict(row) for row in rows]

    def delete_before(self, dataset: str, symbol: str, before_ts_us: int) -> int:
        table = self._table(dataset)
        with self.transaction() as connection:
            cursor = connection.execute(
                f"DELETE FROM {table} WHERE symbol = ? AND ts_us < ?",
                (symbol.strip().upper(), int(before_ts_us)),
            )
            return cursor.rowcount

    def count(self, dataset: str | None = None) -> dict[str, int]:
        tables = [dataset] if dataset else self._tables_in_schema()
        result: dict[str, int] = {}
        with self.transaction() as connection:
            for table in tables:
                row = connection.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()
                result[table] = int(row["n"])
        return result

    def _tables_in_schema(self) -> list[str]:
        return ["bars"] if "CREATE TABLE IF NOT EXISTS bars" in self.schema else ["ticks"]

    @staticmethod
    def _table(dataset: str) -> str:
        if dataset not in ("bars", "ticks"):
            raise ValueError(f"未知数据集: {dataset!r}（只支持 bars / ticks）")
        return dataset

    @staticmethod
    def day_of(ts_us: int) -> str:
        return _day_of(ts_us)
