"""端口（抽象接口）：领域/应用层依赖的契约，由基础设施层实现。"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Iterable, Mapping, Protocol

from .daily_bar import DailyBar
from .entities import JobRunRecord, MarketTick


class Clock(Protocol):
    def now(self) -> datetime:
        """返回当前 UTC 时间。"""
        ...


class MarketDataSource(Protocol):
    @property
    def name(self) -> str:
        """数据源名称，用于审计。"""
        ...

    def fetch(self, symbol: str) -> Iterable[MarketTick]:
        """按标的拉取行情快照。"""
        ...


class SymbolResolver(Protocol):
    """把证券名称解析成标准代码与市场归属。"""

    def resolve(self, name: str) -> tuple[str, str, int]:
        """返回 (标准代码, 证券名称, 市场号)；市场号 1=沪 0=深北。"""
        ...


class DailyBarSource(Protocol):
    """按标的与交易日拉取单根定稿日 K 线。"""

    @property
    def name(self) -> str:
        ...

    def fetch_daily(self, symbol: str, market: int, trade_date: date) -> DailyBar | None:
        """取指定日期的日 K；该源未覆盖该日期时返回 None。"""
        ...


class MarketTickRepository(Protocol):
    def save_many(self, ticks: Iterable[MarketTick]) -> int:
        """幂等写入，返回实际新增条数。"""
        ...

    def total_count(self) -> int:
        ...

    def count_by_symbol(self, symbol: str) -> int:
        ...

    def counts_by_symbol(self) -> dict[str, int]:
        ...

    def delete_before(self, cutoff: datetime) -> int:
        """删除截止时间之前的快照，返回删除条数。"""
        ...


class JobRunRepository(Protocol):
    def start(self, job_name: str, run_id: str, started_at: datetime) -> str:
        ...

    def finish(
        self,
        run_id: str,
        status: str,
        records_processed: int,
        finished_at: datetime,
        message: str = "",
    ) -> None:
        ...

    def latest(self, job_name: str) -> JobRunRecord | None:
        ...


class OperationLog(Protocol):
    def record(
        self,
        action: str,
        detail: Mapping[str, Any],
        level: str = "INFO",
        at: datetime | None = None,
    ) -> None:
        """记录一条结构化操作日志。"""
        ...
