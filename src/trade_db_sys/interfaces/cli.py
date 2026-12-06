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
from ..application.daily_bar_use_case import GetDailyBarUseCase
from ..application.dto import DailyBarCommand, IngestCommand
from ..domain.daily_bar import parse_trade_date
from ..bootstrap import Container, build_container
from ..infrastructure.config import CONFIG_FILES, find_project_root
from ..infrastructure.logging import read_operations
from .store_cli import bind_container, build_store_parser


def _base_dir() -> Path:
    return find_project_root(Path(__file__).resolve())


def _print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2, default=str))


def _container(args: argparse.Namespace) -> Container:
    config_path = Path(args.config).expanduser() if args.config else None
    return build_container(_base_dir(), config_path)


def cmd_init_db(args: argparse.Namespace) -> None:
    container = _container(args)
    print(f"数据库已就绪: {container.settings.db_path}")


def cmd_run_once(args: argparse.Namespace) -> None:
    container = _container(args)
    symbols = [args.symbol] if args.symbol else container.settings.symbols
    if not symbols:
        raise SystemExit("未配置任何 symbol，请在 config/app.json 的 symbols 中补充或使用 --symbol")
    results = [
        asdict(container.ingest.execute(IngestCommand(symbol=symbol)))
        for symbol in symbols
    ]
    _print_json(results)


def cmd_serve(args: argparse.Namespace) -> None:
    container = _container(args)
    symbols = [args.symbol] if args.symbol else container.settings.symbols
    if not symbols:
        raise SystemExit("未配置任何 symbol，请在 config/app.json 的 symbols 中补充或使用 --symbol")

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


def cmd_daily_bar(args: argparse.Namespace) -> None:
    """按股票名称与交易日，双源取数 + 交叉校验 + 输出 + 入库。"""
    container = _container(args)
    use_case: GetDailyBarUseCase = container.daily_bar
    result = use_case.execute(
        DailyBarCommand(
            name=args.name,
            trade_date=parse_trade_date(args.date),
            store=not args.no_store,
            flush=args.flush,
        )
    )
    _print_json(result.to_dict())


def cmd_doctor(args: argparse.Namespace) -> None:
    """配置、目录、数据库、数据源逐项检查，任一失败退出码非 0。"""
    root = _container(args)
    settings = root.settings
    checks: list[dict[str, Any]] = []

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "ok": ok, "detail": detail})

    config_dir = settings.project_root / "config"
    missing = [
        f"{name}.json"
        for name in CONFIG_FILES
        if not (config_dir / f"{name}.json").is_file()
    ]
    add("配置", not missing, "缺失: " + ", ".join(missing) if missing else str(config_dir))
    add("项目根", settings.project_root.is_dir(), str(settings.project_root))
    add("数据保存目录", settings.data_root.is_dir(), str(settings.data_root))
    for name, path in (
        ("数据库目录", settings.db_path.parent),
        ("日志目录", settings.log_dir),
        ("操作日志目录", settings.operation_log_path.parent),
    ):
        add(name, path.is_dir(), str(path))

    try:
        with root.database.transaction() as connection:
            tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
        ok = {"market_ticks", "job_runs"}.issubset(tables)
        add("数据库表", ok, "market_ticks / job_runs" if ok else "缺少核心表")
    except Exception as exc:  # noqa: BLE001 - 自检需要报告所有项
        add("数据库表", False, str(exc))

    add("数据源", bool(root.source.name), root.source.name)
    add("操作日志", settings.operation_log_enabled, str(settings.operation_log_path))

    _print_json(checks)
    if any(not item["ok"] for item in checks):
        raise SystemExit(1)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="trade_db_sys", description="数据采集、处理与持久化后台服务"
    )
    parser.add_argument("--config", help="指定配置目录，或其中任意一个 JSON 文件")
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

    daily = subparsers.add_parser(
        "daily-bar", help="按名称+交易日双源取日K，交叉校验后输出并入库"
    )
    daily.add_argument("name", help="股票名称，如 华胜天成")
    daily.add_argument("date", help="交易日，YYYY-MM-DD 或 YYYYMMDD")
    daily.add_argument("--no-store", action="store_true", help="只取数校验输出，不写入仓库")
    daily.add_argument("--flush", action="store_true", help="入库后立即归档为 Parquet 分区")
    daily.set_defaults(func=cmd_daily_bar)

    subparsers.add_parser("doctor", help="检查配置、目录、数据库、数据源").set_defaults(
        func=cmd_doctor
    )

    build_store_parser(subparsers)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if getattr(args, "command", None) == "store":
            bind_container(args, _container(args))
        args.func(args)
    except Exception as exc:  # noqa: BLE001 - CLI 层统一输出错误
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0
