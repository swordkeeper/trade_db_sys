"""应用层和外部交互的数据传输对象。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from ..domain.daily_bar import BarComparison, CrossCheckResult
from ..domain.entities import JobRunRecord


@dataclass(frozen=True, slots=True)
class IngestCommand:
    symbol: str


@dataclass(frozen=True, slots=True)
class IngestResult:
    job_run_id: str
    symbol: str
    fetched: int
    saved: int
    status: str
    message: str = ""


@dataclass(frozen=True, slots=True)
class MaintainResult:
    job_run_id: str
    deleted: int
    status: str
    cutoff: datetime


@dataclass(frozen=True, slots=True)
class DailyBarCommand:
    """按名称与交易日取日 K 的输入。"""

    name: str
    trade_date: date
    store: bool = True
    flush: bool = False


@dataclass(frozen=True, slots=True)
class DailyBarResult:
    """交叉校验通过后的输出；未通过时包含原因与逐字段比对。"""

    symbol: str
    name: str
    trade_date: date
    passed: bool
    bar: dict[str, Any] | None
    sources: tuple[str, ...]
    comparisons: tuple[BarComparison, ...] = ()
    reason: str = ""
    stored: int = 0
    storage: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_check(cls, check: CrossCheckResult) -> "DailyBarResult":
        return cls(
            symbol=check.bar.symbol,
            name=check.bar.name,
            trade_date=check.bar.trade_date,
            passed=check.passed,
            bar=check.bar.to_dict() if check.passed else None,
            sources=check.sources,
            comparisons=check.comparisons,
            reason=check.reason,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "name": self.name,
            "trade_date": self.trade_date.isoformat(),
            "passed": self.passed,
            "reason": self.reason,
            "sources": list(self.sources),
            "bar": self.bar,
            "comparisons": [
                {"field": c.field, "left": c.left, "right": c.right,
                 "difference": c.difference, "tolerance": c.tolerance, "matched": c.matched}
                for c in self.comparisons
            ],
            "stored": self.stored,
            "storage": self.storage,
        }


@dataclass(frozen=True, slots=True)
class StatusSnapshot:
    generated_at: datetime
    total_ticks: int
    per_symbol: dict[str, int]
    last_ingest: JobRunRecord | None
