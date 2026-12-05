"""应用层和外部交互的数据传输对象。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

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
class StatusSnapshot:
    generated_at: datetime
    total_ticks: int
    per_symbol: dict[str, int]
    last_ingest: JobRunRecord | None
