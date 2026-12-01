"""日报极端技术指标的历史分位判定（纯计算）。

指标值由服务层用正式因子与指数日线现算后传入；本模块只做历史分位、排名、
连续天数与上一次出现日期的判定，不读库、不落库。
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from datetime import date
from typing import Literal

ExtremeSide = Literal["high", "low"]

EXTREME_TAIL_PCT = 1.0
"""历史尾部占比不超过该值记为 ``extreme``。"""

NOTABLE_TAIL_PCT = 5.0
"""历史尾部占比不超过该值记为 ``notable``；超过则不提示。"""

MIN_HISTORY_DAYS = 250
"""历史样本少于该天数时不判定，避免分位失真。"""


@dataclass(frozen=True)
class ExtremeIndicatorSpec:
    """一个被监测的技术指标。

    Attributes:
        key: 稳定的指标键，进入日报事实块。
        label: 中文名称。
        feature_key: 特征行中的取值键。
        unit: 展示单位：``""``、``"%"``、``"倍"`` 或 ``"天"``。
        sides: 允许提示的方向；单边指标（如回撤只有向下的极端）只填一侧。
        decimals: 展示小数位。
    """

    key: str
    label: str
    feature_key: str
    unit: str
    sides: tuple[ExtremeSide, ...] = ("high", "low")
    decimals: int = 2


@dataclass(frozen=True)
class ExtremeReading:
    """单个指标在报告日的极端判定结果。"""

    key: str
    label: str
    value: float
    display_value: str
    side: ExtremeSide
    level: Literal["extreme", "notable"]
    percentile: float
    tail_pct: float
    rank: int
    sample_days: int
    sample_start: date
    streak_days: int
    previous_date: date | None


def up_down_streaks(closes: list[float]) -> list[float]:
    """计算每个交易日的连涨（正）/ 连跌（负）天数。

    平盘记 0 并中断连续计数；首日没有前收盘，记 0。

    Args:
        closes: 按日期升序的收盘价。

    Returns:
        与 ``closes`` 等长的带符号连续天数。
    """
    result: list[float] = []
    streak = 0
    for idx, close in enumerate(closes):
        if idx == 0:
            result.append(0.0)
            continue
        prev = closes[idx - 1]
        sign = 1 if close > prev else -1 if close < prev else 0
        if sign == 0:
            streak = 0
        elif streak * sign > 0:
            streak += sign
        else:
            streak = sign
        result.append(float(streak))
    return result


def _tail_share(sorted_history: list[float], value: float, side: ExtremeSide) -> float:
    """返回历史样本中比 ``value`` 更极端的占比（%）。"""
    n = len(sorted_history)
    if side == "high":
        beyond = n - bisect_right(sorted_history, value)
    else:
        beyond = bisect_left(sorted_history, value)
    return beyond / n * 100


def _format_value(value: float, unit: str, decimals: int) -> str:
    """格式化指标展示值。"""
    if unit == "天":
        days = int(value)
        return f"连涨 {days} 天" if days > 0 else f"连跌 {-days} 天" if days < 0 else "平盘"
    text = f"{value:+.{decimals}f}" if unit == "%" else f"{value:.{decimals}f}"
    return f"{text}{unit}" if unit else text


def detect_extremes(
    dates: list[date],
    rows: list[dict[str, float | None]],
    specs: tuple[ExtremeIndicatorSpec, ...],
    sample_start: date,
) -> list[ExtremeReading]:
    """判定报告日（序列最后一天）处在历史尾部的指标。

    历史样本为 ``sample_start`` 起、报告日之前的全部有效值（不含报告日本身）。
    比报告日更极端的历史占比不超过 ``NOTABLE_TAIL_PCT`` 才提示；连续天数与
    上一次出现都用同一历史样本、同一尾部门槛逐日判定，保证口径一致。

    Args:
        dates: 按日期升序的交易日，最后一天为报告日。
        rows: 与 ``dates`` 等长的特征行。
        specs: 被监测指标。
        sample_start: 历史样本起点（含）。

    Returns:
        触发提示的指标，``extreme`` 在前，同级按尾部占比升序。
    """
    if not dates or len(dates) != len(rows):
        return []
    readings: list[ExtremeReading] = []
    for spec in specs:
        series = [
            (trade_date, row.get(spec.feature_key))
            for trade_date, row in zip(dates, rows)
            if trade_date >= sample_start
        ]
        valid = [
            (trade_date, float(value))
            for trade_date, value in series
            if value is not None and math.isfinite(float(value))
        ]
        if len(valid) < MIN_HISTORY_DAYS + 1 or valid[-1][0] != dates[-1]:
            continue
        current = valid[-1][1]
        history = sorted(value for _, value in valid[:-1])
        for side in spec.sides:
            tail = _tail_share(history, current, side)
            if tail > NOTABLE_TAIL_PCT:
                continue
            n = len(history)
            if side == "high":
                rank = n - bisect_right(history, current) + 1
            else:
                rank = bisect_left(history, current) + 1
            in_tail = [_tail_share(history, value, side) <= NOTABLE_TAIL_PCT for _, value in valid]
            streak = 0
            for flag in reversed(in_tail):
                if not flag:
                    break
                streak += 1
            previous_date = None
            for idx in range(len(valid) - streak - 1, -1, -1):
                if in_tail[idx]:
                    previous_date = valid[idx][0]
                    break
            readings.append(
                ExtremeReading(
                    key=spec.key,
                    label=spec.label,
                    value=round(current, 4),
                    display_value=_format_value(current, spec.unit, spec.decimals),
                    side=side,
                    level="extreme" if tail <= EXTREME_TAIL_PCT else "notable",
                    percentile=round(_tail_share(history, current, "low"), 2),
                    tail_pct=round(tail, 2),
                    rank=rank,
                    sample_days=n,
                    sample_start=valid[0][0],
                    streak_days=streak,
                    previous_date=previous_date,
                )
            )
    return sorted(readings, key=lambda item: (item.level != "extreme", item.tail_pct, item.key))
