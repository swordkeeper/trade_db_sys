"""业务用例编排。"""

from __future__ import annotations

from uuid import uuid4

from ..domain.entities import MarketTick, RetentionPolicy
from ..domain.errors import ValidationError
from ..domain.ports import (
    Clock,
    JobRunRepository,
    MarketDataSource,
    MarketTickRepository,
    OperationLog,
)
from .dto import IngestCommand, IngestResult, MaintainResult, StatusSnapshot


class IngestTicksUseCase:
    """拉取行情 -> 校验 -> 幂等落库 -> 记录任务与操作日志。"""

    def __init__(
        self,
        source: MarketDataSource,
        ticks: MarketTickRepository,
        jobs: JobRunRepository,
        op_log: OperationLog,
        clock: Clock,
    ) -> None:
        self._source = source
        self._ticks = ticks
        self._jobs = jobs
        self._op_log = op_log
        self._clock = clock

    def execute(self, command: IngestCommand) -> IngestResult:
        symbol = command.symbol.strip().upper()
        if not symbol:
            raise ValidationError("symbol 不能为空")

        run_id = uuid4().hex
        started_at = self._clock.now()
        self._jobs.start("ingest_ticks", run_id, started_at)

        try:
            fetched = list(self._source.fetch(symbol))
            valid: list[MarketTick] = []
            rejected = 0
            for tick in fetched:
                if tick.is_valid() and tick.normalized_symbol() == symbol:
                    valid.append(tick)
                else:
                    rejected += 1

            saved = self._ticks.save_many(valid)
            finished_at = self._clock.now()
            self._jobs.finish(run_id, "SUCCEEDED", saved, finished_at)
            self._op_log.record(
                "ingest.completed",
                {
                    "run_id": run_id,
                    "symbol": symbol,
                    "source": self._source.name,
                    "fetched": len(fetched),
                    "valid": len(valid),
                    "rejected": rejected,
                    "saved": saved,
                },
                at=finished_at,
            )
            return IngestResult(run_id, symbol, len(fetched), saved, "SUCCEEDED")
        except Exception as exc:  # noqa: BLE001 - 统一转为任务失败审计
            finished_at = self._clock.now()
            self._jobs.finish(run_id, "FAILED", 0, finished_at, str(exc))
            self._op_log.record(
                "ingest.failed",
                {"run_id": run_id, "symbol": symbol, "error": str(exc)},
                level="ERROR",
                at=finished_at,
            )
            raise


class GetStatusUseCase:
    def __init__(
        self,
        ticks: MarketTickRepository,
        jobs: JobRunRepository,
        clock: Clock,
    ) -> None:
        self._ticks = ticks
        self._jobs = jobs
        self._clock = clock

    def execute(self) -> StatusSnapshot:
        return StatusSnapshot(
            generated_at=self._clock.now(),
            total_ticks=self._ticks.total_count(),
            per_symbol=self._ticks.counts_by_symbol(),
            last_ingest=self._jobs.latest("ingest_ticks"),
        )


class MaintainDataUseCase:
    """按保留策略清理过期数据。"""

    def __init__(
        self,
        policy: RetentionPolicy,
        ticks: MarketTickRepository,
        jobs: JobRunRepository,
        op_log: OperationLog,
        clock: Clock,
    ) -> None:
        self._policy = policy
        self._ticks = ticks
        self._jobs = jobs
        self._op_log = op_log
        self._clock = clock

    def execute(self) -> MaintainResult:
        run_id = uuid4().hex
        started_at = self._clock.now()
        cutoff = self._policy.cutoff(started_at)
        self._jobs.start("maintain_data", run_id, started_at)

        try:
            deleted = self._ticks.delete_before(cutoff)
            finished_at = self._clock.now()
            self._jobs.finish(run_id, "SUCCEEDED", deleted, finished_at)
            self._op_log.record(
                "maintain.completed",
                {"run_id": run_id, "cutoff": cutoff.isoformat(), "deleted": deleted},
                at=finished_at,
            )
            return MaintainResult(run_id, deleted, "SUCCEEDED", cutoff)
        except Exception as exc:  # noqa: BLE001
            finished_at = self._clock.now()
            self._jobs.finish(run_id, "FAILED", 0, finished_at, str(exc))
            self._op_log.record(
                "maintain.failed",
                {"run_id": run_id, "error": str(exc)},
                level="ERROR",
                at=finished_at,
            )
            raise
