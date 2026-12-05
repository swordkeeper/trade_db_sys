"""本地模拟数据源，用于骨架运行和测试。"""

from __future__ import annotations

import random
from decimal import Decimal
from typing import Iterator

from ...domain.entities import MarketTick
from ...domain.ports import Clock


class MockMarketDataSource:
    name = "mock"

    def __init__(self, clock: Clock) -> None:
        self._clock = clock

    def fetch(self, symbol: str) -> Iterator[MarketTick]:
        now = self._clock.now()
        rng = random.Random(f"{symbol}-{now.strftime('%Y%m%d%H%M')}")
        base = Decimal("100") + Decimal(rng.randint(0, 10_000)) / Decimal("100")

        for index in range(3):
            price = base + Decimal(rng.randint(-200, 200)) / Decimal("100")
            yield MarketTick(
                symbol=symbol,
                price=price,
                volume=rng.randint(1, 1_000),
                captured_at=now.replace(microsecond=index * 1_000),
                source=self.name,
                meta={"seq": index},
            )
