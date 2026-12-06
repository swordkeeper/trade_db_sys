"""三类数据的表结构与 Parquet schema。

数据分类：
- instrument（标的/股票信息）：小数据，存 catalog.db
- bar（K线）：中到大，热库 + Parquet 归档
- tick（分时/逐笔）：高频大量，热库 + Parquet 归档

时间统一用 int64 微秒时间戳（epoch microseconds）：紧凑、排序快、跨库一致。
"""

from __future__ import annotations

import pyarrow as pa

CATALOG_SCHEMA = """
CREATE TABLE IF NOT EXISTS instruments (
    symbol      TEXT PRIMARY KEY,
    name        TEXT NOT NULL DEFAULT '',
    exchange    TEXT NOT NULL DEFAULT '',
    market      TEXT NOT NULL DEFAULT '',
    currency    TEXT NOT NULL DEFAULT '',
    lot_size    INTEGER NOT NULL DEFAULT 1,
    tick_size   REAL NOT NULL DEFAULT 0,
    status      TEXT NOT NULL DEFAULT 'ACTIVE',
    meta        TEXT NOT NULL DEFAULT '{}',
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS partitions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset      TEXT NOT NULL,
    symbol       TEXT NOT NULL,
    interval     TEXT NOT NULL,
    date         TEXT NOT NULL,
    part         INTEGER NOT NULL DEFAULT 0,
    path         TEXT NOT NULL,
    rows         INTEGER NOT NULL DEFAULT 0,
    bytes        INTEGER NOT NULL DEFAULT 0,
    min_ts_us    INTEGER NOT NULL,
    max_ts_us    INTEGER NOT NULL,
    created_at   TEXT NOT NULL,
    UNIQUE (dataset, symbol, interval, date, part)
);
CREATE INDEX IF NOT EXISTS idx_partitions_lookup
    ON partitions(dataset, symbol, interval, date);

CREATE TABLE IF NOT EXISTS ingest_watermark (
    dataset      TEXT NOT NULL,
    symbol       TEXT NOT NULL,
    interval     TEXT NOT NULL,
    last_ts_us   INTEGER NOT NULL DEFAULT 0,
    total_written INTEGER NOT NULL DEFAULT 0,
    updated_at   TEXT NOT NULL,
    PRIMARY KEY (dataset, symbol, interval)
);

CREATE TABLE IF NOT EXISTS store_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    at          TEXT NOT NULL,
    action      TEXT NOT NULL,
    detail      TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_store_events_at ON store_events(at);
"""

HOT_SCHEMA = """
CREATE TABLE IF NOT EXISTS bars (
    symbol     TEXT    NOT NULL,
    interval   TEXT    NOT NULL,
    ts_us      INTEGER NOT NULL,
    open       REAL    NOT NULL,
    high       REAL    NOT NULL,
    low        REAL    NOT NULL,
    close      REAL    NOT NULL,
    volume     REAL    NOT NULL DEFAULT 0,
    amount     REAL    NOT NULL DEFAULT 0,
    source     TEXT    NOT NULL DEFAULT '',
    updated_us INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (symbol, interval, ts_us)
);
CREATE INDEX IF NOT EXISTS idx_bars_ts ON bars(ts_us);

CREATE TABLE IF NOT EXISTS ticks (
    symbol    TEXT    NOT NULL,
    ts_us     INTEGER NOT NULL,
    price     REAL    NOT NULL,
    volume    REAL    NOT NULL DEFAULT 0,
    bid       REAL,
    ask       REAL,
    source    TEXT    NOT NULL DEFAULT '',
    PRIMARY KEY (symbol, ts_us, source)
);
CREATE INDEX IF NOT EXISTS idx_ticks_ts ON ticks(ts_us);
"""

# Parquet：列式、带压缩，字段顺序与 hot 表对齐
BAR_ARROW_SCHEMA = pa.schema(
    [
        ("symbol", pa.string()),
        ("interval", pa.string()),
        ("ts_us", pa.int64()),
        ("open", pa.float64()),
        ("high", pa.float64()),
        ("low", pa.float64()),
        ("close", pa.float64()),
        ("volume", pa.float64()),
        ("amount", pa.float64()),
        ("source", pa.string()),
        ("updated_us", pa.int64()),
    ]
)

TICK_ARROW_SCHEMA = pa.schema(
    [
        ("symbol", pa.string()),
        ("ts_us", pa.int64()),
        ("price", pa.float64()),
        ("volume", pa.float64()),
        ("bid", pa.float64()),
        ("ask", pa.float64()),
        ("source", pa.string()),
    ]
)

ARROW_SCHEMAS = {"bars": BAR_ARROW_SCHEMA, "ticks": TICK_ARROW_SCHEMA}


class StoreError(RuntimeError):
    """存储层错误。"""
