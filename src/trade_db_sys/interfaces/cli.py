"""命令行入口。"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any, Sequence

from .. import __version__
from ..application.dto import IngestCommand
from ..bootstrap import Container, build_container
from ..infrastructure.logging import read_operations

_BASE_DIR = Path(__file__).resolve().parents[3]


def _print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2, default=str))


def _container(args: argparse.Namespace) -> Container:
    config_path = Path(args.config).expanduser() if args.config else None
    return build_container(_BASE_DIR, config_path)


def cmd_init_db(args: argparse.Namespace) -> None:
    container = _container(args)
    print(f"数据库已就绪: {container.settings.db_path}")


def cmd_run_once(args: argparse.Namespace) -> None:
    container = _container(args)
    symbols = [args.symbol] if args.symbol else container.settings.symbols
    if not symbols:
        raise SystemExit("未配置任何 symbol，请在 config/settings.json 中补充或使用 --symbol")
    results = [
        asdict(container.ingest.execute(IngestCommand(symbol=symbol)))
        for symbol in symbols
    ]
    _print_json(results)


def cmd_serve(args: argparse.Namespace) -> None:
    container = _container(args)
    symbols = [args.symbol] if args.symbol else container.settings.symbols
    if not symbols:
        raise SystemExit("未配置任何 symbol，请在 config/settings.json 中补充或使用 --symbol")

    def run_batch() -> None:
        for symbol in symbols:
            result = container.ingest.execute(IngestCommand(symbol=symbol))
            container.logger.info(
                "ingest batch completed: symbol=%s saved=%s", symbol, result.saved
            )

    container.logger.info(
        "service started: source=%s symbols=%s interval=%ss",
        container.settings.data_source,
        ",".join(symbols),
        container.settings.poll_interval_seconds,
    )
    container.scheduler.start(run_batch)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        container.logger.info("shutdown signal received")
    finally:
        container.scheduler.stop()
        container.scheduler.wait()
        container.logger.info("service stopped")


def cmd_status(args: argparse.Namespace) -> None:
    container = _container(args)
    _print_json(asdict(container.status.execute()))


def cmd_maintain(args: argparse.Namespace) -> None:
    container = _container(args)
    _print_json(asdict(container.maintain.execute()))


def cmd_operations(args: argparse.Namespace) -> None:
    container = _container(args)
    _print_json(read_operations(container.settings.operation_log_path, args.limit))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="trade_db_sys", description="数据采集、处理与持久化后台服务"
    )
    parser.add_argument("--config", help="指定配置文件路径（JSON）")
    parser.add_argument("--version", action="version", version=__version__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("init-db", help="初始化数据库表结构").set_defaults(
        func=cmd_init_db
    )

    run_once = subparsers.add_parser("run-once", help="执行一次采集任务")
    run_once.add_argument("--symbol", help="标的代码，默认使用配置中的全部标的")
    run_once.set_defaults(func=cmd_run_once)

    serve = subparsers.add_parser("serve", help="常驻运行定时采集")
    serve.add_argument("--symbol", help="标的代码，默认使用配置中的全部标的")
    serve.set_defaults(func=cmd_serve)

    subparsers.add_parser("status", help="查看数据统计与最近任务").set_defaults(
        func=cmd_status
    )
    subparsers.add_parser("maintain", help="按保留策略清理过期数据").set_defaults(
        func=cmd_maintain
    )

    operations = subparsers.add_parser("operations", help="查看结构化操作日志")
    operations.add_argument("--limit", type=int, default=50, help="返回最近 N 条")
    operations.set_defaults(func=cmd_operations)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        args.func(args)
    except Exception as exc:  # noqa: BLE001 - CLI 层统一输出错误
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0
