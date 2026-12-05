"""领域实体与值对象。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Mapping


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True, slots=True)
class MarketTick:
    """一条行情快照。"""

    symbol: str
    price: Decimal
    volume: int
    captured_at: datetime
    source: str
    meta: Mapping[str, Any] = field(default_factory=dict)

    def normalized_symbol(self) -> str:
        return self.symbol.strip().upper()

    def is_valid(self) -> bool:
        return bool(self.symbol.strip()) and self.price > 0 and self.volume >= 0


@dataclass(frozen=True, slots=True)
class JobRunRecord:
    """一次后台任务的执行记录。"""

    run_id: str
    job_name: str
    status: str
    started_at: datetime
    finished_at: datetime | None = None
    records_processed: int = 0
    message: str = ""


@dataclass(frozen=True, slots=True)
class RetentionPolicy:
    """数据保留策略。"""

    days: int

    def cutoff(self, now: datetime | None = None) -> datetime:
        reference = now or utcnow()
        return reference - timedelta(days=self.days)
