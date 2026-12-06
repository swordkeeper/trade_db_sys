"""同花顺日 K 适配器（K 线数据源第 2 种）。

接口：d.10jqka.com.cn/v6/line/hs_{代码}/01/last.js（JSONP）
已确认字段（见 docs/09-数据源/同花顺-K线.md）：
  列0 日期YYYYMMDD  列1 开  列2 高  列3 低  列4 收
  列5 量(股，需÷100转手)  列6 额(元，需÷10000转万元)  列7 换手率
列序为「开-高-低-收」，与东财不同，按位置显式取值。
成交额原始为元，按统一口径 ÷10000 转万元后交给领域实体。

覆盖限制：last.js 固定返回最近 140 根（约半年），更早日期返回 None。
"""

from __future__ import annotations

import json
import re
from datetime import date
from decimal import Decimal

from ...domain.daily_bar import DailyBar, parse_trade_date, yuan_to_wan
from ...domain.errors import DataSourceError
from ...domain.ports import DailyBarSource
from .http_fetcher import HttpFetcher

DAILY_URL = "https://d.10jqka.com.cn/v6/line/hs_{symbol}/01/last.js"


class TonghuashunDailySource:
    name = "tonghuashun"

    def __init__(self, fetcher: HttpFetcher) -> None:
        self._fetcher = fetcher

    def fetch_daily(self, symbol: str, market: int, trade_date: date) -> DailyBar | None:
        # 市场号在同花顺 URL 里不体现，hs_ 前缀对沪深通用。
        url = DAILY_URL.format(symbol=symbol)
        raw = self._fetcher.fetch(url)
        payload = _parse_jsonp(raw)
        sec_name = str(payload.get("name", ""))
        data = str(payload.get("data", ""))

        target = trade_date.strftime("%Y%m%d")
        for row in data.split(";"):
            cells = row.split(",")
            if cells and cells[0] == target:
                volume_shares = Decimal(cells[5])
                volume_lots = int((volume_shares / Decimal(100)).to_integral_value())
                return DailyBar(
                    symbol=symbol,
                    name=sec_name,
                    trade_date=parse_trade_date(cells[0]),
                    open=Decimal(cells[1]),
                    high=Decimal(cells[2]),   # 同花顺列2=高
                    low=Decimal(cells[3]),    # 同花顺列3=低
                    close=Decimal(cells[4]),  # 同花顺列4=收
                    volume_lots=volume_lots,
                    amount_wan=yuan_to_wan(Decimal(cells[6])),
                    source=self.name,
                )
        return None


def _parse_jsonp(raw: str) -> dict:
    """剥掉 quotebridge_v6_line_xxx_last(...) 外壳，取内部 JSON。"""
    match = re.search(r"\((.*)\)\s*;?$", raw.strip(), re.S)
    if not match:
        raise DataSourceError(f"同花顺返回不是合法 JSONP: {raw[:120]}")
    try:
        return json.loads(match.group(1))
    except json.JSONDecodeError as exc:
        raise DataSourceError(f"同花顺 JSONP 解析失败: {raw[:120]}") from exc
