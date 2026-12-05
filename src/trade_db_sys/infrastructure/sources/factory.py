"""数据源注册表与工厂：新增数据源时只需注册，无需改动用例层。"""

from __future__ import annotations

from collections.abc import Callable

from ...domain.errors import DataSourceError
from ...domain.ports import Clock, MarketDataSource
from ..config import Settings
from .mock_source import MockMarketDataSource

SourceFactory = Callable[[Settings, Clock], MarketDataSource]

_REGISTRY: dict[str, SourceFactory] = {}


def register_source(name: str, factory: SourceFactory) -> None:
    _REGISTRY[name.strip().lower()] = factory


def build_source(settings: Settings, clock: Clock) -> MarketDataSource:
    name = settings.data_source.strip().lower()
    factory = _REGISTRY.get(name)
    if factory is None:
        raise DataSourceError(
            f"未知数据源 {name!r}，已注册: {sorted(_REGISTRY) or '[]'}"
        )
    return factory(settings, clock)


register_source("mock", lambda settings, clock: MockMarketDataSource(clock))
