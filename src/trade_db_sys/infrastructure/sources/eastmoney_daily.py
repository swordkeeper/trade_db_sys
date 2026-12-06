"""东方财富日 K 适配器（K 线数据源第 1 种）。

接口：push2his.eastmoney.com/api/qt/stock/kline/get
已确认字段（见 docs/09-数据源/东方财富-K线.md）：
  f51 日期  f52 开  f53 收  f54 高  f55 低  f56 量(手)  f57 额(元)
列序为「开-收-高-低」，与其它源不同，本适配器已按 f 代号显式取值，不依赖位置顺序。
成交额原始为元，按统一口径 ÷10000 转万元后交给领域实体。
"""

from __future__ import annotations

import json
from datetime import date

from ...domain.daily_bar import DailyBar, parse_trade_date, yuan_to_wan
from ...domain.errors import DataSourceError
from ...domain.ports import DailyBarSource
from .http_fetcher import HttpFetcher

KLINE_URL = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
FIELDS1 = "f1,f2,f3,f4,f5"
FIELDS2 = "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61"
REFERER = "https://quote.eastmoney.com/"


class EastmoneyDailySource:
    name = "eastmoney"

    def __init__(self, fetcher: HttpFetcher) -> None:
        self._fetcher = fetcher

    def fetch_daily(self, symbol: str, market: int, trade_date: date) -> DailyBar | None:
        beg = trade_date.strftime("%Y%m%d")
        url = (
            f"{KLINE_URL}?secid={market}.{symbol}"
            f"&fields1={FIELDS1}&fields2={FIELDS2}"
            f"&klt=101&fqt=0&beg={beg}&end={beg}&lmt=10"
        )
        raw = self._fetcher.fetch(url, referer=REFERER)
        try:
            payload = json.loads(raw)
            data = payload["data"]
            lines = data["klines"]
            sec_name = str(data.get("name", ""))
        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            raise DataSourceError(f"东财日 K 返回结构异常: {raw[:200]}") from exc

        target = trade_date.strftime("%Y-%m-%d")
        for line in lines:
            cells = line.split(",")
            if cells and cells[0] == target:
                return DailyBar(
                    symbol=symbol,
                    name=sec_name,
                    trade_date=parse_trade_date(cells[0]),
                    open=_dec(cells[1]),
                    close=_dec(cells[2]),      # f53 收盘
                    high=_dec(cells[3]),       # f54 最高
                    low=_dec(cells[4]),        # f55 最低
                    volume_lots=int(float(cells[5])),
                    amount_wan=yuan_to_wan(_dec(cells[6])),
                    source=self.name,
                )
        return None


def _dec(value: str):
    from decimal import Decimal
    return Decimal(str(value))
