"""证券名称解析：调用东财搜索建议接口，返回代码/名称/市场号。

字段确认依据（2026-12-06 实测 华胜天成 / 贵州茅台）：
- Code      证券代码，如 600410
- Name      证券名称，如 华胜天成
- QuoteID   市场.代码，如 1.600410（同时就是东财 secid）
- MarketType 1=沪，0=深北
"""

from __future__ import annotations

import json
import urllib.parse

from ...domain.errors import DataSourceError, ValidationError
from .http_fetcher import HttpFetcher

SEARCH_URL = "https://searchapi.eastmoney.com/api/suggest/get"


class EastmoneySymbolResolver:
    def __init__(self, fetcher: HttpFetcher) -> None:
        self._fetcher = fetcher

    def resolve(self, name: str) -> tuple[str, str, int]:
        keyword = name.strip()
        if not keyword:
            raise ValidationError("证券名称不能为空")

        params = urllib.parse.urlencode({"input": keyword, "type": 14, "count": 10})
        url = f"{SEARCH_URL}?{params}"
        raw = self._fetcher.fetch(url, referer="https://quote.eastmoney.com/")

        try:
            payload = json.loads(raw)
            rows = payload["QuotationCodeTable"]["Data"]
        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            raise DataSourceError(f"名称解析返回结构异常: {raw[:200]}") from exc

        if not rows:
            raise DataSourceError(f"未找到证券名称 {keyword!r}")

        # 名称精确命中优先；没命中取第一条 A 股。
        exact = next((row for row in rows if row.get("Name") == keyword), None)
        row = exact or next((r for r in rows if r.get("Classify") == "AStock"), rows[0])

        code = str(row.get("Code", "")).strip()
        resolved_name = str(row.get("Name", "")).strip()
        if not code:
            raise DataSourceError(f"名称解析结果缺少代码: {keyword!r}")

        market = self._market_of(row, code)
        return code, resolved_name, market

    @staticmethod
    def _market_of(row: dict, code: str) -> int:
        """市场号：1=上海，0=深圳/北交所（与东财 secid 前缀一致）。"""
        quote_id = str(row.get("QuoteID", ""))
        if "." in quote_id:
            prefix = quote_id.split(".", 1)[0]
            if prefix.isdigit():
                return int(prefix)
        market_type = row.get("MarketType")
        if str(market_type).isdigit():
            return int(market_type)
        return 1 if code.startswith(("6", "9")) else 0
