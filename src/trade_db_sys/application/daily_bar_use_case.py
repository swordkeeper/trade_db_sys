"""日 K 取数用例：名称解析 -> 两源取数 -> 交叉校验 -> 输出 -> 交给仓库存储。

职责边界：
- 本层只做取数、筛选、交叉校验与结果整理；
- 存储委托给 StorageEngine（它写入独立的数据仓库目录），本层不决定分区与组织方式；
- 只有两源交叉校验通过才产出结果、才允许入库。
"""

from __future__ import annotations

from typing import Sequence

from ..domain.daily_bar import (
    CrossCheckResult,
    cross_check,
    is_delisted_or_st,
    to_storage_row,
)
from ..domain.errors import DataSourceError, ValidationError
from ..domain.ports import DailyBarSource, OperationLog, SymbolResolver
from ..infrastructure.storage import StorageEngine
from .dto import DailyBarCommand, DailyBarResult


class GetDailyBarUseCase:
    def __init__(
        self,
        resolver: SymbolResolver,
        sources: Sequence[DailyBarSource],
        store: StorageEngine,
        op_log: OperationLog,
    ) -> None:
        if len(sources) < 2:
            raise ValidationError("交叉校验至少需要两个数据源")
        self._resolver = resolver
        self._sources = tuple(sources)
        self._store = store
        self._op_log = op_log

    def execute(self, command: DailyBarCommand) -> DailyBarResult:
        # 1) 名称 -> 代码
        symbol, name, market = self._resolver.resolve(command.name)

        # 2) 用户长期规则：ST / 退市整只剔除，按三处名称查（此处为解析后当前名 + 输入名）
        if is_delisted_or_st(name) or is_delisted_or_st(command.name):
            self._op_log.record(
                "daily_bar.rejected",
                {"symbol": symbol, "name": name, "reason": "ST/退市标的按规则剔除"},
                level="WARN",
            )
            raise ValidationError(f"{name}（{symbol}）属于 ST / 退市标的，按规则剔除")

        # 3) 两源同时取指定交易日的日 K
        fetched: list[tuple[str, object]] = []
        misses: list[str] = []
        for source in self._sources:
            try:
                bar = source.fetch_daily(symbol, market, command.trade_date)
            except Exception as exc:  # noqa: BLE001 - 单源失败不影响另一源，记录后继续
                self._op_log.record(
                    "daily_bar.source_failed",
                    {"source": source.name, "symbol": symbol,
                     "date": command.trade_date.isoformat(), "error": str(exc)},
                    level="ERROR",
                )
                misses.append(f"{source.name}: {type(exc).__name__}")
                continue
            if bar is None:
                misses.append(f"{source.name}: 未覆盖该交易日")
            else:
                fetched.append((source.name, bar))

        if len(fetched) < 2:
            detail = "; ".join(misses)
            self._op_log.record(
                "daily_bar.insufficient_sources",
                {"symbol": symbol, "date": command.trade_date.isoformat(), "detail": detail},
                level="WARN",
            )
            raise DataSourceError(f"有效数据源不足两个，无法交叉校验：{detail}")

        # 4) 交叉校验
        first = fetched[0][1]
        check: CrossCheckResult | None = None
        for other_name, other in fetched[1:]:
            check = cross_check(first, other)  # type: ignore[arg-type]
            if not check.passed:
                break

        assert check is not None
        result = DailyBarResult.from_check(check)

        # 5) 校验通过才输出并交给仓库存储
        if check.passed and command.store:
            self._store.upsert_instrument(
                symbol, name=name, exchange="SH" if market == 1 else "SZ",
                market=str(market), currency="CNY", meta={"sources": list(result.sources)},
            )
            row = to_storage_row(check)
            saved = self._store.write_bars(symbol, [row], "1d")
            result = DailyBarResult(
                symbol=result.symbol, name=result.name, trade_date=result.trade_date,
                passed=True, bar=result.bar, sources=result.sources,
                comparisons=result.comparisons, stored=saved,
            )
            if command.flush:
                self._store.flush("bars", symbol, "1d")
            result = DailyBarResult(
                symbol=result.symbol, name=result.name, trade_date=result.trade_date,
                passed=True, bar=result.bar, sources=result.sources,
                comparisons=result.comparisons, stored=result.stored,
                storage={"dataset": "bars", "symbol": symbol, "interval": "1d",
                         "root": str(self._store.paths.root),
                         "archived": command.flush},
            )

        self._op_log.record(
            "daily_bar.completed",
            {"symbol": symbol, "name": name, "date": command.trade_date.isoformat(),
             "passed": check.passed, "sources": list(result.sources),
             "stored": result.stored, "reason": result.reason},
            level="INFO" if check.passed else "WARN",
        )
        return result
