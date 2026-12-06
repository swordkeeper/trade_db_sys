"""依赖组装（组合根）：唯一知道所有具体实现的位置。"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from .application.use_cases import GetStatusUseCase, IngestTicksUseCase, MaintainDataUseCase
from .domain.entities import RetentionPolicy
from .domain.ports import MarketDataSource
from .infrastructure.clock import SystemClock
from .infrastructure.config import Settings, load_settings
from .infrastructure.db.connection import Database
from .infrastructure.db.repositories import (
    SqliteJobRunRepository,
    SqliteMarketTickRepository,
)
from .infrastructure.logging import JsonlOperationLog, configure_logging
from .infrastructure.scheduler import IntervalScheduler
from .infrastructure.sources.factory import build_source
from .infrastructure.storage import StorageEngine


@dataclass
class Container:
    settings: Settings
    logger: logging.Logger
    operation_log: JsonlOperationLog
    database: Database
    source: MarketDataSource
    ingest: IngestTicksUseCase
    status: GetStatusUseCase
    maintain: MaintainDataUseCase
    scheduler: IntervalScheduler
    store: StorageEngine


def build_container(base_dir: Path, config_path: Path | None = None) -> Container:
    settings = load_settings(base_dir, config_path)
    settings.ensure_dirs()

    logger = configure_logging(settings)
    clock = SystemClock()
    database = Database(settings.db_path)
    database.initialize()

    operation_log = JsonlOperationLog(
        settings.operation_log_path,
        max_bytes=settings.operation_log_max_bytes,
        backup_count=settings.operation_log_backup_count,
        enabled=settings.operation_log_enabled,
    )
    source = build_source(settings, clock)
    ticks = SqliteMarketTickRepository(database)
    jobs = SqliteJobRunRepository(database)
    policy = RetentionPolicy(settings.retention_days)
    store = StorageEngine(settings.data_root)
    store.initialize()

    return Container(
        settings=settings,
        logger=logger,
        operation_log=operation_log,
        database=database,
        source=source,
        ingest=IngestTicksUseCase(source, ticks, jobs, operation_log, clock),
        status=GetStatusUseCase(ticks, jobs, clock),
        maintain=MaintainDataUseCase(policy, ticks, jobs, operation_log, clock),
        scheduler=IntervalScheduler(settings.poll_interval_seconds, logger),
        store=store,
    )
