"""长期存储的命令行子命令（store 命令组）。"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from ..bootstrap import Container
from ..infrastructure.storage import StorageEngine


def _print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2, default=str))


def _parse_ts(value: str | None) -> int | None:
    """接受微秒整数时间戳，或 ISO 8601 时间字符串。"""
    if value is None or value == "":
        return None
    value = value.strip()
    try:
        return int(value)
    except ValueError:
        pass
    text = value.replace("Z", "+00:00")
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return int(moment.timestamp() * 1_000_000)


def cmd_store_status(args: argparse.Namespace) -> None:
    store: StorageEngine = args.container.store
    _print_json(store.status())


def cmd_store_instrument(args: argparse.Namespace) -> None:
    store: StorageEngine = args.container.store
    fields: dict[str, Any] = {}
    for key in ("name", "exchange", "market", "currency"):
        value = getattr(args, key, None)
        if value is not None:
            fields[key] = value
    if getattr(args, "lot_size", None) is not None:
        fields["lot_size"] = args.lot_size
    if getattr(args, "tick_size", None) is not None:
        fields["tick_size"] = args.tick_size
    store.upsert_instrument(args.symbol, **fields)
    _print_json(store.get_instrument(args.symbol))


def cmd_store_instruments(args: argparse.Namespace) -> None:
    store: StorageEngine = args.container.store
    _print_json(store.catalog.list_instruments(args.limit))


def cmd_store_write(args: argparse.Namespace) -> None:
    """从 JSON 文件批量写入。

    文件格式：[{"ts_us": 1764931200000000, "open": 1, ...}, ...]
    也接受 ISO 字符串字段 "ts"，会自动转成微秒时间戳。
    """
    store: StorageEngine = args.container.store
    source = Path(args.file)
    with source.open("r", encoding="utf-8") as handle:
        rows = json.load(handle)
    if not isinstance(rows, list):
        raise ValueError("JSON 文件顶层必须是数组")

    normalized: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("每条记录必须是对象")
        item = dict(row)
        if "ts" in item and "ts_us" not in item:
            item["ts_us"] = _parse_ts(str(item.pop("ts")))
        if item.get("ts_us") is None:
            raise ValueError("每条记录必须有 ts_us 或 ts")
        normalized.append(item)

    if args.dataset == "bars":
        saved = store.write_bars(args.symbol, normalized, args.interval)
    else:
        saved = store.write_ticks(args.symbol, normalized)
    _print_json({"dataset": args.dataset, "symbol": args.symbol, "given": len(normalized), "saved": saved})


def cmd_store_flush(args: argparse.Namespace) -> None:
    store: StorageEngine = args.container.store
    result = store.flush(
        args.dataset,
        args.symbol,
        args.interval,
        before_ts_us=_parse_ts(args.before),
        batch_size=args.batch_size,
    )
    _print_json(result)


def cmd_store_query(args: argparse.Namespace) -> None:
    store: StorageEngine = args.container.store
    rows = store.query(
        args.dataset,
        args.symbol,
        start_ts_us=_parse_ts(args.start),
        end_ts_us=_parse_ts(args.end),
        interval=args.interval,
    )
    if args.limit > 0:
        rows = rows[: args.limit]
    _print_json({"count": len(rows), "rows": rows})


def cmd_store_query_by_date(args: argparse.Namespace) -> None:
    """按日期范围查该级别全部股票（双维快查的日期方向）。"""
    from datetime import timedelta, timezone

    store: StorageEngine = args.container.store
    start = _parse_ts(args.start)
    end = _parse_ts(args.end)
    # --date 是更方便的日线入口：按市场时区 +08:00 把整天展开为半开区间。
    if getattr(args, "date", None):
        market_tz = timezone(timedelta(hours=8))
        day = datetime.strptime(args.date.strip(), "%Y-%m-%d").replace(tzinfo=market_tz)
        start = int(day.timestamp() * 1_000_000)
        end = int((day + timedelta(days=1)).timestamp() * 1_000_000)
    rows = store.query_by_date(
        args.dataset,
        interval=args.interval,
        start_ts_us=start,
        end_ts_us=end,
    )
    if args.limit > 0:
        rows = rows[: args.limit]
    _print_json({"count": len(rows), "rows": rows})


def cmd_store_events(args: argparse.Namespace) -> None:
    store: StorageEngine = args.container.store
    _print_json(store.recent_events(args.limit))


def build_store_parser(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    store = subparsers.add_parser("store", help="长期数据存储（SQLite + Parquet）")
    actions = store.add_subparsers(dest="store_action", required=True)

    status = actions.add_parser("status", help="查看三层存储状态")
    status.set_defaults(func=cmd_store_status)

    instrument = actions.add_parser("instrument", help="登记或更新标的（小数据）")
    instrument.add_argument("symbol", help="标的代码")
    instrument.add_argument("--name", help="名称")
    instrument.add_argument("--exchange", help="交易所")
    instrument.add_argument("--market", help="市场")
    instrument.add_argument("--currency", help="币种")
    instrument.add_argument("--lot-size", type=int)
    instrument.add_argument("--tick-size", type=float)
    instrument.set_defaults(func=cmd_store_instrument)

    instruments = actions.add_parser("instruments", help="列出已登记标的")
    instruments.add_argument("--limit", type=int, default=100)
    instruments.set_defaults(func=cmd_store_instruments)

    write = actions.add_parser("write", help="从 JSON 文件批量写入")
    write.add_argument("dataset", choices=["bars", "ticks"])
    write.add_argument("symbol")
    write.add_argument("--file", required=True, help="JSON 文件路径")
    write.add_argument(
        "--interval", default="1d",
        help="K线级别子库：1m/15m/30m/1d/1w，默认 1d 日线；ticks 忽略",
    )
    write.set_defaults(func=cmd_store_write)

    flush = actions.add_parser("flush", help="把热数据归档成 Parquet 分区")
    flush.add_argument("dataset", choices=["bars", "ticks"])
    flush.add_argument("symbol")
    flush.add_argument("--interval", default="1d", help="K线周期，默认 1d；ticks 忽略")
    flush.add_argument("--before", help="只归档该时间之前的数据（ISO 或微秒）")
    flush.add_argument("--batch-size", type=int, default=100_000)
    flush.set_defaults(func=cmd_store_flush)

    query = actions.add_parser("query", help="按股票+时间范围查询（自动合并热+冷）")
    query.add_argument("dataset", choices=["bars", "ticks"])
    query.add_argument("symbol")
    query.add_argument("--interval", default="1d", help="K线级别子库，默认 1d；ticks 忽略")
    query.add_argument("--start", help="起始时间（ISO 或微秒，含）")
    query.add_argument("--end", help="结束时间（ISO 或微秒，不含）")
    query.add_argument("--limit", type=int, default=100, help="0 表示不限制")
    query.set_defaults(func=cmd_store_query)

    query_date = actions.add_parser("query-by-date", help="按日期范围查全部股票（双维快查）")
    query_date.add_argument("dataset", choices=["bars"], help="目前只支持 bars")
    query_date.add_argument("--interval", default="1d", help="K线级别子库，默认 1d")
    query_date.add_argument("--date", help="交易日 YYYY-MM-DD，按 +08:00 展开为整天（日线常用）")
    query_date.add_argument("--start", help="起始时间（ISO 或微秒，含）")
    query_date.add_argument("--end", help="结束时间（ISO 或微秒，不含）")
    query_date.add_argument("--limit", type=int, default=100, help="0 表示不限制")
    query_date.set_defaults(func=cmd_store_query_by_date)

    events = actions.add_parser("events", help="查看存储操作审计")
    events.add_argument("--limit", type=int, default=20)
    events.set_defaults(func=cmd_store_events)


def bind_container(args: argparse.Namespace, container: Container) -> None:
    """把 container 挂到 args 上，供 store 子命令取用。"""
    args.container = container
