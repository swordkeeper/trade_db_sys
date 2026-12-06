"""StorageEngine：长期存储的统一门面。

对外四个动作：
- write_bars / write_ticks：高频写入热库（幂等）
- flush：把热库里指定时间之前的数据批量转成 Parquet 分区并登记
- query：按时间范围自动合并热库 + Parquet 归档，去重排序
- status：汇总三层存储的状态

上层不用知道数据在哪一层。
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .archive import ArchiveStore
from .bars import normalize_interval, partition_key, validate_bar
from .catalog import CatalogDB
from .hot import HotStore
from .paths import StoragePaths
from .schema import StoreError


class StorageEngine:
    TICK_INTERVAL = "tick"

    def __init__(self, data_root: Path) -> None:
        self.paths = StoragePaths(data_root)
        self.catalog = CatalogDB(self.paths.catalog_db)
        self.hot = HotStore(self.paths.hot_db)
        self.archive = ArchiveStore(self.paths)

    def initialize(self) -> None:
        self.paths.ensure()
        self.catalog.initialize()
        self.hot.initialize()
        self.catalog.record_event("store.initialized", {"root": str(self.paths.root)})

    # ---- 写标的（小数据）----

    def upsert_instrument(self, symbol: str, **fields: Any) -> None:
        self.catalog.upsert_instrument(symbol, **fields)

    def get_instrument(self, symbol: str) -> dict[str, Any] | None:
        return self.catalog.get_instrument(symbol)

    # ---- 高频写行情 ----

    def write_bars(
        self, symbol: str, rows: Iterable[Mapping[str, Any]], interval: str = "1d"
    ) -> int:
        """写入 K 线。同一根 K 线重抓时覆盖刷新，不改周期就传默认日线。

        每根 K 线先经 OHLC 校验与字段归一化，再以 (symbol, interval, ts_us)
        为键 upsert；因此盘中反复抓取只会刷新那根 K 线，不会产生重复行。
        """
        normalized_interval = normalize_interval(interval)
        payload: list[dict[str, Any]] = []
        for row in rows:
            clean = validate_bar(row)
            clean["symbol"] = symbol.strip().upper()
            clean["interval"] = normalized_interval
            payload.append(clean)
        if not payload:
            return 0
        saved = self.hot.write_bars(payload)
        latest = max(int(row["ts_us"]) for row in payload)
        self.catalog.advance_watermark("bars", symbol, normalized_interval, latest, saved)
        return saved

    def write_ticks(self, symbol: str, rows: Iterable[Mapping[str, Any]]) -> int:
        payload = [dict(row, symbol=symbol) for row in rows]
        saved = self.hot.write_ticks(payload)
        if payload:
            latest = max(int(row["ts_us"]) for row in payload)
            self.catalog.advance_watermark("ticks", symbol, self.TICK_INTERVAL, latest, saved)
        return saved

    # ---- 归档（冷数据）----

    def flush(
        self,
        dataset: str,
        symbol: str,
        interval: str = "1d",
        before_ts_us: int | None = None,
        batch_size: int = 100_000,
    ) -> dict[str, Any]:
        """把热库数据按日期切成 Parquet 分区，登记后从热库移除。

        before_ts_us 为 None 时归档全部热数据；否则只归档该时间点之前的数据。
        分批写入避免一次性把大批量数据堆进内存。
        """
        if dataset not in ("bars", "ticks"):
            raise StoreError(f"未知数据集: {dataset!r}")
        interval = self._effective_interval(dataset, interval)
        normalized = symbol.strip().upper()
        rows = self.hot.read_rows(dataset, normalized, interval, end_ts_us=before_ts_us)
        if not rows:
            return {"dataset": dataset, "symbol": normalized, "partitions": 0, "rows": 0}

        by_bucket: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            bucket = partition_key(interval, int(row["ts_us"]))
            by_bucket[bucket].append(row)

        written = 0
        parts = 0
        for bucket in sorted(by_bucket):
            bucket_rows = by_bucket[bucket]
            for offset in range(0, len(bucket_rows), batch_size):
                chunk = bucket_rows[offset : offset + batch_size]
                part = offset // batch_size
                meta = self.archive.write_partition(
                    dataset, normalized, interval, bucket, chunk, part
                )
                self.catalog.add_partition(meta)
                written += int(meta["rows"])
                parts += 1

        cutoff = max(int(row["ts_us"]) for row in rows) + 1
        self.hot.delete_before(dataset, normalized, interval, cutoff)
        self.catalog.record_event(
            "store.flushed",
            {
                "dataset": dataset,
                "symbol": normalized,
                "interval": interval,
                "partitions": parts,
                "rows": written,
            },
        )
        return {
            "dataset": dataset,
            "symbol": normalized,
            "interval": interval,
            "partitions": parts,
            "rows": written,
        }

    # ---- 查询（热 + 冷自动合并）----

    def query(
        self,
        dataset: str,
        symbol: str,
        start_ts_us: int | None = None,
        end_ts_us: int | None = None,
        interval: str = "1d",
        columns: Sequence[str] | None = None,
    ) -> list[dict[str, Any]]:
        if dataset not in ("bars", "ticks"):
            raise StoreError(f"未知数据集: {dataset!r}")
        interval = self._effective_interval(dataset, interval)
        normalized = symbol.strip().upper()

        partitions = self.catalog.list_partitions(
            dataset, normalized, interval, start_ts_us, end_ts_us
        )
        files = [entry["path"] for entry in partitions]
        cold = self.archive.read_partitions(dataset, files, start_ts_us, end_ts_us, columns)
        hot_rows = self.hot.read_rows(
            dataset, normalized, interval, start_ts_us, end_ts_us
        )

        # hot 放在后面，去重时热库的新值覆盖已归档的旧值
        merged = cold + hot_rows
        # 与表主键一致：bars 按 (symbol, interval, ts_us)，ticks 按 (symbol, ts_us, source)
        key_fields = (
            ("symbol", "interval", "ts_us")
            if dataset == "bars"
            else ("symbol", "ts_us", "source")
        )
        deduped = {tuple(row.get(field) for field in key_fields): row for row in merged}
        ordered = sorted(deduped.values(), key=lambda row: int(row["ts_us"]))
        if columns:
            ordered = [
                {name: row.get(name) for name in columns}
                for row in ordered
            ]
        return ordered

    # ---- 状态 ----

    def status(self) -> dict[str, Any]:
        catalog_counts = self.catalog.counts()
        return {
            "root": str(self.paths.root),
            "catalog": catalog_counts,
            "hot": self.hot.count(),
            "archived_rows": catalog_counts["archived_rows"],
            "archived_bytes": catalog_counts["archived_bytes"],
            "symbols": list(self.catalog.all_symbols()),
            "watermarks": self._all_watermarks(),
        }

    def recent_events(self, limit: int = 20) -> list[dict[str, Any]]:
        return self.catalog.recent_events(limit)

    @classmethod
    def _effective_interval(cls, dataset: str, interval: str) -> str:
        """ticks 没有周期概念，统一用固定键，保证写/归档/查三处一致。"""
        return cls.TICK_INTERVAL if dataset == "ticks" else (interval or "1m")

    def _all_watermarks(self) -> list[dict[str, Any]]:
        with self.catalog.transaction() as connection:
            rows = connection.execute(
                "SELECT * FROM ingest_watermark ORDER BY dataset, symbol, interval"
            ).fetchall()
        return [dict(row) for row in rows]
