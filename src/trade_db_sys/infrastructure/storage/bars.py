"""K 线专用领域规则：周期、时间节点、分区粒度、字段校验。

一套规则被写入、归档、查询共用，保证三处口径一致。

约定：
- 唯一键 = (symbol, interval, ts_us)。同一根 K 线重抓时覆盖刷新。
- 时间节点 ts_us = K 线周期起始时刻，epoch 微秒，按市场时区(+08:00)解释。
- 日线/周线数据量大但单行稀疏，按年分区；分钟线按月分区，控制单文件大小。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

from .schema import StoreError

DEFAULT_INTERVAL = "1d"
MARKET_TZ = timezone(timedelta(hours=8))

# 规范周期 -> 分区粒度。日线及以上按年，分钟线按月。
INTERVALS: dict[str, str] = {
    "1m": "month",
    "5m": "month",
    "15m": "month",
    "30m": "month",
    "1h": "month",
    "1d": "year",
    "1w": "year",
}

_ALIASES: dict[str, str] = {
    "1min": "1m", "m1": "1m", "min1": "1m",
    "5min": "5m", "m5": "5m", "min5": "5m",
    "15min": "15m", "m15": "15m", "min15": "15m",
    "30min": "30m", "m30": "30m", "min30": "30m",
    "60m": "1h", "1hour": "1h", "h1": "1h", "hour": "1h",
    "d": "1d", "1day": "1d", "day": "1d", "daily": "1d",
    "w": "1w", "1week": "1w", "week": "1w", "weekly": "1w",
}

BAR_FIELDS = (
    "symbol",
    "interval",
    "ts_us",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "amount",
    "source",
    "updated_us",
)


def normalize_interval(value: Any) -> str:
    """把周期别名归一到标准键；空值取默认日线。"""
    if value is None or str(value).strip() == "":
        return DEFAULT_INTERVAL
    key = str(value).strip().lower().replace(" ", "")
    key = _ALIASES.get(key, key)
    if key not in INTERVALS:
        raise StoreError(
            f"未知 K 线周期 {value!r}；支持 {', '.join(INTERVALS)}"
        )
    return key


def parse_ts(value: Any) -> int:
    """把时间节点解析为 epoch 微秒。

    接受：微秒整数、ISO 8601 字符串、纯日期字符串（按市场时区 +08:00）。
    没有时区的字符串按市场时区解释，不默认 UTC。
    """
    if value is None or str(value).strip() == "":
        raise StoreError("K 线缺少时间节点 ts_us")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return int(value)
    text = str(value).strip().replace("Z", "+00:00")
    try:
        return int(text)
    except ValueError:
        pass
    try:
        moment = datetime.fromisoformat(text)
    except ValueError as exc:
        raise StoreError(f"无法解析时间节点 {value!r}") from exc
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=MARKET_TZ)
    return int(moment.timestamp() * 1_000_000)


def partition_key(interval: str, ts_us: int) -> str:
    """按周期粒度返回分区键：year -> YYYY，month -> YYYY-MM。"""
    normalized = normalize_interval(interval)
    moment = datetime.fromtimestamp(int(ts_us) / 1_000_000, tz=MARKET_TZ)
    return moment.strftime("%Y") if INTERVALS[normalized] == "year" else moment.strftime("%Y-%m")


def validate_bar(row: Mapping[str, Any]) -> dict[str, Any]:
    """校验单根 K 线并归一化字段，返回可直接入库的字典。

    open/high/low/close 必须能构成合法蜡烛图：high 不低于开收，low 不高于开收。
    """
    required = ("ts_us", "open", "high", "low", "close")
    missing = [name for name in required if row.get(name) is None]
    if missing:
        raise StoreError(f"K 线缺字段: {', '.join(missing)}")
    try:
        ts_us = parse_ts(row["ts_us"])
        open_ = float(row["open"])
        high = float(row["high"])
        low = float(row["low"])
        close = float(row["close"])
        volume = float(row.get("volume", 0) or 0)
        amount = float(row.get("amount", 0) or 0)
    except (TypeError, ValueError) as exc:
        raise StoreError(f"K 线数值字段非法: {exc}") from exc

    if ts_us <= 0:
        raise StoreError("K 线时间节点必须为正数")
    if high < max(open_, close) or low > min(open_, close) or low > high:
        raise StoreError(
            f"K 线 OHLC 不合法: open={open_} high={high} low={low} close={close}"
        )
    if volume < 0 or amount < 0:
        raise StoreError("成交量与成交额不能为负")

    return {
        "ts_us": ts_us,
        "open": open_,
        "high": high,
        "low": low,
        "close": close,
        "volume": volume,
        "amount": amount,
        "source": str(row.get("source", "") or ""),
    }
