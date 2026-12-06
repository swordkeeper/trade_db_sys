"""日 K 线领域实体与交叉校验规则。

一个日 K 线固定包含七个业务字段：
    日期、开盘价、收盘价、最高价、最低价、成交量（手）、成交额（万元）

后台的职责止于：取数 -> 筛选 -> 交叉校验 -> 输出统一结果。
统一口径：成交量=手、成交额=万元。仓库侧按级别子库 (symbol, ts_us) 组织存储，
本模块不关心存储细节，只在 to_storage_row 处按仓库契约输出万元。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Mapping

from .errors import ValidationError


@dataclass(frozen=True, slots=True)
class DailyBar:
    """一根定稿日 K 线（七字段 + 来源追溯）。"""

    symbol: str
    name: str
    trade_date: date
    open: Decimal
    close: Decimal
    high: Decimal
    low: Decimal
    volume_lots: int          # 成交量，单位：手
    amount_wan: Decimal       # 成交额，单位：万元
    source: str

    def is_valid(self) -> bool:
        """OHLC 自洽 + 量额非负 + 代码非空。"""
        if not self.symbol.strip():
            return False
        if self.high < max(self.open, self.close) or self.low > min(self.open, self.close):
            return False
        if self.low > self.high:
            return False
        if self.volume_lots < 0 or self.amount_wan < 0:
            return False
        return True

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["trade_date"] = self.trade_date.isoformat()
        for key in ("open", "close", "high", "low", "amount_wan"):
            data[key] = str(self.__getattribute__(key))
        return data


@dataclass(frozen=True, slots=True)
class BarComparison:
    """两源同一根 K 线的逐字段比对结果。"""

    field: str
    left: Any
    right: Any
    difference: Any
    tolerance: Any
    matched: bool


@dataclass(frozen=True, slots=True)
class CrossCheckResult:
    """交叉校验的总判定。"""

    passed: bool
    bar: DailyBar
    comparisons: tuple[BarComparison, ...]
    sources: tuple[str, ...]
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "bar": self.bar.to_dict(),
            "sources": list(self.sources),
            "reason": self.reason,
            "comparisons": [asdict(item) for item in self.comparisons],
        }


# 容差：价格为 A 股最小变动单位 0.01 元；量按手取整后允许 1 手；
# 额单位为万元，容差 0.0001 万元（= 1 元尾差），与旧的元口径 1 元等价。
PRICE_TOLERANCE = Decimal("0.01")
VOLUME_TOLERANCE_LOTS = 1
AMOUNT_TOLERANCE_WAN = Decimal("0.0001")

# 元 -> 万元换算：两源原始成交额均为元，入库/校验统一用万元。
YUAN_PER_WAN = Decimal("10000")


def yuan_to_wan(value: Any) -> Decimal:
    """把元金额换算为万元（保留原始精度）。"""
    amount = _num(value)
    return amount / YUAN_PER_WAN

_PRICE_FIELDS = ("open", "close", "high", "low")


def _num(value: Any) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def cross_check(
    left: DailyBar,
    right: DailyBar,
    *,
    price_tolerance: Decimal = PRICE_TOLERANCE,
    volume_tolerance: int = VOLUME_TOLERANCE_LOTS,
    amount_tolerance: Decimal = AMOUNT_TOLERANCE_WAN,
) -> CrossCheckResult:
    """对两源同一标的同一日期的 K 线做逐字段交叉校验。

    全部一致时返回 passed=True，bar 取左源（第 1 数据源）为准。
    任一字段超容差或日期/代码不一致时返回 passed=False，不产出可入库结果。
    """
    comparisons: list[BarComparison] = []

    if left.trade_date != right.trade_date or left.symbol != right.symbol:
        raise ValidationError(
            f"两源 K 线身份不一致：{left.symbol}@{left.trade_date} vs "
            f"{right.symbol}@{right.trade_date}"
        )

    for field in _PRICE_FIELDS:
        a = _num(getattr(left, field))
        b = _num(getattr(right, field))
        diff = abs(a - b)
        comparisons.append(
            BarComparison(field, str(a), str(b), str(diff), str(price_tolerance), diff <= price_tolerance)
        )

    a_vol, b_vol = left.volume_lots, right.volume_lots
    vol_diff = abs(a_vol - b_vol)
    comparisons.append(
        BarComparison("volume_lots", a_vol, b_vol, vol_diff, volume_tolerance, vol_diff <= volume_tolerance)
    )

    a_amt, b_amt = _num(left.amount_wan), _num(right.amount_wan)
    amt_diff = abs(a_amt - b_amt)
    comparisons.append(
        BarComparison("amount_wan", str(a_amt), str(b_amt), str(amt_diff), str(amount_tolerance),
                      amt_diff <= amount_tolerance)
    )

    failed = [item.field for item in comparisons if not item.matched]
    passed = not failed and left.is_valid() and right.is_valid()
    reason = "" if passed else ("字段不一致: " + ", ".join(failed) if failed else "OHLC 或量额校验失败")
    return CrossCheckResult(
        passed=passed,
        bar=left,
        comparisons=tuple(comparisons),
        sources=(left.source, right.source),
        reason=reason,
    )


def parse_trade_date(value: str | date) -> date:
    """把 YYYY-MM-DD / YYYYMMDD 统一解析为 date。"""
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    text = str(value).strip().replace("-", "")
    if len(text) != 8 or not text.isdigit():
        raise ValidationError(f"交易日格式非法（应为 YYYY-MM-DD 或 YYYYMMDD）：{value!r}")
    try:
        return datetime.strptime(text, "%Y%m%d").date()
    except ValueError as exc:
        raise ValidationError(f"交易日不是有效日期：{value!r}") from exc


def to_storage_row(result: CrossCheckResult) -> dict[str, Any]:
    """把校验通过的 K 线转成仓库 bars 表接受的行格式。

    时间按市场时区 +08:00 取当日零点，转为 epoch 微秒；
    成交量=手、成交额=万元（仓库 validate_bar 会再归一一次）。
    """
    from datetime import time, timedelta, timezone

    market_tz = timezone(timedelta(hours=8))
    moment = datetime.combine(result.bar.trade_date, time.min, tzinfo=market_tz)
    return {
        "ts_us": int(moment.timestamp() * 1_000_000),
        "open": float(result.bar.open),
        "high": float(result.bar.high),
        "low": float(result.bar.low),
        "close": float(result.bar.close),
        "volume": float(result.bar.volume_lots),
        "amount": float(result.bar.amount_wan),
        "source": "+".join(result.sources),
    }


def is_delisted_or_st(name: str) -> bool:
    """按用户长期规则剔除 ST / *ST / SST / S*ST 与退市标的。"""
    upper = name.upper().replace(" ", "")
    return "ST" in upper or "退" in name
