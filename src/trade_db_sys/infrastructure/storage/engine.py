"""StorageEngine：长期存储的统一门面。

K 线按 5 个级别分独立子库（bars/<interval>/{hot.db, archive/}），
本门面按 interval 路由到对应子库；ticks 仍在全局 hot.db + archive/ticks。

对外动作：
- write_bars / write_ticks：高频写入热库（幂等，upsert）
- flush：把热库里指定时间之前的数据批量转成 Parquet 分区并登记
- query：按股票 + 时间范围查询，自动合并该级别热库 + 归档
- query_by_date：按日期范围查全部股票（走 bar_date_index 反查 + 逐股取数）
- status：汇总三层存储状态

上层不用知道数据在哪一层、在哪一个子库。
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .archive import ArchiveStore
from .bars import MARKET_TZ, normalize_interval, partition_key, validate_bar
from .catalog import CatalogDB
from .hot import HotStore
from .paths import BAR_INTERVALS, StoragePaths
from .schema import BAR_HOT_SCHEMA, TICK_HOT_SCHEMA, StoreError


class StorageEngine:
    TICK_INTERVAL = "tick"

    def __init__(self, data_root: Path) -> None:
        self.paths = StoragePaths(data_root)
        self.catalog = CatalogDB(self.paths.catalog_db)
        # 5 个 K 线级别子库，各自一个热库
        self.bars: dict[str, HotStore] = {
            interval: HotStore(self.paths.bar_hot_db(interval), BAR_HOT_SCHEMA)
            for interval in BAR_INTERVALS
        }
        # ticks 热库（不属于 K 线级别体系）
        self.ticks_store = HotStore(self.paths.hot_db, TICK_HOT_SCHEMA)
        self.archive = ArchiveStore(self.paths)

    def initialize(self) -> None:
        self.paths.ensure()
        self.catalog.initialize()
        for store in self.bars.values():
            store.initialize()
        self.ticks_store.initialize()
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
        """写入 K 线到对应级别子库。同一根 K 线重抓时覆盖刷新，不改周期就传默认日线。

        每根 K 线先经 OHLC 校验与字段归一化，再以子库内 (symbol, ts_us) 为键 upsert；
        成交额以万元、成交量以手入库。写入后同步登记日期→股票反查索引。
        """
        normalized_interval = normalize_interval(interval)
        payload: list[dict[str, Any]] = []
        for row in rows:
            clean = validate_bar(row)
            clean["symbol"] = symbol.strip().upper()
            payload.append(clean)
        if not payload:
            return 0
        saved = self.bars[normalized_interval].write_bars(payload)

        latest = max(int(row["ts_us"]) for row in payload)
        self.catalog.advance_watermark("bars", symbol, normalized_interval, latest, saved)
        # 同步登记日期→股票反查索引（每根 K 线一条）
        for row in payload:
            self.catalog.upsert_bar_date_index(
                normalized_interval, self._trade_date(row["ts_us"]), row["symbol"], int(row["ts_us"])
            )
        return saved

    def write_ticks(self, symbol: str, rows: Iterable[Mapping[str, Any]]) -> int:
        payload = [dict(row, symbol=symbol) for row in rows]
        saved = self.ticks_store.write_ticks(payload)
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

        K 线按 interval 路由到对应子库；ticks 走全局热库。
        before_ts_us 为 None 时归档全部热数据；否则只归档该时间点之前的数据。
        """
        if dataset not in ("bars", "ticks"):
            raise StoreError(f"未知数据集: {dataset!r}")
        store, interval = self._route(dataset, interval)
        normalized = symbol.strip().upper()
        rows = store.read_rows(dataset, normalized, end_ts_us=before_ts_us)
        if not rows:
            return {"dataset": dataset, "symbol": normalized, "interval": interval,
                    "partitions": 0, "rows": 0}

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
        store.delete_before(dataset, normalized, cutoff)
        self.catalog.record_event(
            "store.flushed",
            {"dataset": dataset, "symbol": normalized, "interval": interval,
             "partitions": parts, "rows": written},
        )
        return {"dataset": dataset, "symbol": normalized, "interval": interval,
                "partitions": parts, "rows": written}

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
        """按股票 + 时间范围查询（自动合并热+冷），走主键前缀/分区，最快。"""
        if dataset not in ("bars", "ticks"):
            raise StoreError(f"未知数据集: {dataset!r}")
        store, interval = self._route(dataset, interval)
        normalized = symbol.strip().upper()

        partitions = self.catalog.list_partitions(
            dataset, normalized, interval, start_ts_us, end_ts_us
        )
        files = [entry["path"] for entry in partitions]
        cold = self.archive.read_partitions(dataset, files, start_ts_us, end_ts_us, columns)
        hot_rows = store.read_rows(dataset, normalized, start_ts_us, end_ts_us)

        # hot 放在后面，去重时热库的新值覆盖已归档的旧值
        merged = cold + hot_rows
        # 子库内 bars 主键 (symbol, ts_us)，ticks 主键 (symbol, ts_us, source)
        key_fields = ("symbol", "ts_us") if dataset == "bars" else ("symbol", "ts_us", "source")
        deduped = {tuple(row.get(field) for field in key_fields): row for row in merged}
        ordered = sorted(deduped.values(), key=lambda row: int(row["ts_us"]))
        if columns:
            ordered = [{name: row.get(name) for name in columns} for row in ordered]
        return ordered

    def query_by_date(
        self,
        dataset: str,
        interval: str = "1d",
        start_ts_us: int | None = None,
        end_ts_us: int | None = None,
        columns: Sequence[str] | None = None,
    ) -> list[dict[str, Any]]:
        """按日期范围查全部股票（双维快查的日期方向）。

        step 1: catalog.bar_date_index 按 interval + ts_us 范围给出命中的 (symbol, ts_us)；
        step 2: 按 symbol 分组，对该级别子库逐股 query 取 OHLCV（走主键，快）；
        step 3: 合并按 ts_us 排序。索引只给身份，行情仍从子库取，不复制第二份数据。
        """
        if dataset != "bars":
            raise StoreError("query_by_date 目前只支持 bars（K 线）")
        interval = normalize_interval(interval)
        entries = self.catalog.list_bar_date_index(interval, start_ts_us, end_ts_us)
        if not entries:
            return []

        by_symbol: dict[str, list[int]] = defaultdict(list)
        for entry in entries:
            by_symbol[entry["symbol"]].append(int(entry["ts_us"]))

        rows: list[dict[str, Any]] = []
        for symbol, stamps in by_symbol.items():
            got = self.query(
                "bars", symbol, min(stamps), max(stamps) + 1, interval=interval, columns=columns
            )
            rows.extend(got)
        rows.sort(key=lambda row: (int(row["ts_us"]), str(row.get("symbol", ""))))
        return rows

    # ---- 状态 ----

    def status(self) -> dict[str, Any]:
        catalog_counts = self.catalog.counts()
        return {
            "root": str(self.paths.root),
            "catalog": catalog_counts,
            "bar_stores": {
                interval: self.bars[interval].count("bars")["bars"] for interval in BAR_INTERVALS
            },
            "ticks_hot": self.ticks_store.count("ticks")["ticks"],
            "archived_rows": catalog_counts["archived_rows"],
            "archived_bytes": catalog_counts["archived_bytes"],
            "symbols": list(self.catalog.all_symbols()),
            "watermarks": self._all_watermarks(),
        }

    def recent_events(self, limit: int = 20) -> list[dict[str, Any]]:
        return self.catalog.recent_events(limit)

    # ---- 内部 ----

    def _route(self, dataset: str, interval: str) -> tuple[HotStore, str]:
        """按数据集/周期定位热库与规范 interval。"""
        if dataset == "bars":
            normalized = normalize_interval(interval)
            return self.bars[normalized], normalized
        return self.ticks_store, self.TICK_INTERVAL

    @staticmethod
    def _trade_date(ts_us: int) -> str:
        return datetime.fromtimestamp(int(ts_us) / 1_000_000, tz=MARKET_TZ).strftime("%Y-%m-%d")

    def _all_watermarks(self) -> list[dict[str, Any]]:
        with self.catalog.transaction() as connection:
            rows = connection.execute(
                "SELECT * FROM ingest_watermark ORDER BY dataset, symbol, interval"
            ).fetchall()
        return [dict(row) for row in rows]
