"""hot.db：近期高频写入层（SQLite WAL + upsert 覆盖）。

设计要点：
- bars 用 UPSERT：同一根 K 线（symbol+interval+ts_us）重抓时覆盖刷新，
  这正是 K 线的真实行为——盘中 open 不变，high/low/close/volume 持续更新
- ticks 用 INSERT OR IGNORE：逐笔事件不可变，重复抓取不产生新行
- executemany 批量写，单条写也能扛
- WAL 让读者不阻塞写者
- flush 后可按水位删除已归档数据，热库保持小体积
"""

from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Sequence

from .schema import HOT_SCHEMA


def _day_of(ts_us: int) -> str:
    return datetime.fromtimestamp(ts_us / 1_000_000, tz=timezone.utc).strftime("%Y-%m-%d")


class HotStore:
    def __init__(self, path: Path) -> None:
        self.path = path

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
            connection.executescript(HOT_SCHEMA)

    # ---- 高频写入 ----

    def write_bars(self, rows: Iterable[Mapping[str, Any]]) -> int:
        now_us = time.time_ns() // 1_000
        payload = [
            (
                str(row["symbol"]).strip().upper(),
                str(row.get("interval", "1d")),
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
                    (symbol, interval, ts_us, open, high, low, close,
                     volume, amount, source, updated_us)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(symbol, interval, ts_us) DO UPDATE SET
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
        symbol: str,
        interval: str = "1d",
        start_ts_us: int | None = None,
        end_ts_us: int | None = None,
    ) -> list[dict[str, Any]]:
        table = self._table(dataset)
        clauses = ["symbol = ?"]
        values: list[Any] = [symbol.strip().upper()]
        if table == "bars":
            clauses.append("interval = ?")
            values.append(interval)
        if start_ts_us is not None:
            clauses.append("ts_us >= ?")
            values.append(int(start_ts_us))
        if end_ts_us is not None:
            clauses.append("ts_us < ?")
            values.append(int(end_ts_us))
        where = " AND ".join(clauses)
        with self.transaction() as connection:
            rows = connection.execute(
                f"SELECT * FROM {table} WHERE {where} ORDER BY ts_us, symbol", values
            ).fetchall()
        return [dict(row) for row in rows]

    def delete_before(
        self, dataset: str, symbol: str, interval: str, before_ts_us: int
    ) -> int:
        table = self._table(dataset)
        clauses = ["symbol = ?", "ts_us < ?"]
        values: list[Any] = [symbol.strip().upper(), int(before_ts_us)]
        if table == "bars":
            clauses.append("interval = ?")
            values.append(interval)
        with self.transaction() as connection:
            cursor = connection.execute(
                f"DELETE FROM {table} WHERE {' AND '.join(clauses)}", values
            )
            return cursor.rowcount

    def count(self, dataset: str | None = None) -> dict[str, int]:
        tables = [dataset] if dataset else ["bars", "ticks"]
        result: dict[str, int] = {}
        with self.transaction() as connection:
            for table in tables:
                row = connection.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()
                result[table] = int(row["n"])
        return result

    @staticmethod
    def _table(dataset: str) -> str:
        if dataset not in ("bars", "ticks"):
            raise ValueError(f"未知数据集: {dataset!r}（只支持 bars / ticks）")
        return dataset

    @staticmethod
    def day_of(ts_us: int) -> str:
        return _day_of(ts_us)
