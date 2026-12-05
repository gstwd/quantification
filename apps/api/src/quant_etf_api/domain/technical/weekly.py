"""日线聚合为周线：供个人预测判断形态前置趋势与大级别背景。

口径：

- 按交易日所在 ISO 自然周分组（周一至周日），开盘取本周第一个有开盘价的交易日，最高 / 最低取
  本周极值，收盘取本周最后一个交易日，成交额求和（本周任一交易日缺成交额时为空）。
- ``week_end`` 是本周最后一个有数据的交易日；最后一周可能尚未走完，``trading_days`` 记录本周已有的
  交易日数，由使用方结合交易日历判断是否完整。
- 周均线按周收盘计算，周期不足时为空。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

WEEKLY_MA_PERIODS = (10, 20, 40)
"""周线均线周期：约对应 50 / 100 / 200 日均线。"""


@dataclass(frozen=True)
class DailyBarInput:
    """聚合周线所需的一根日线。"""

    trade_date: date
    open: float | None
    high: float | None
    low: float | None
    close: float
    turnover: float | None
    """成交额（元）；缺失时为空。"""


def aggregate_weekly(bars: list[DailyBarInput], count: int) -> list[dict[str, Any]]:
    """把按日期升序的日线聚合为周线，返回最近 ``count`` 根（含周均线）。

    Args:
        bars: 按交易日升序排列的日线。
        count: 返回的周线根数上限；均线使用全部输入计算，因此输入应多覆盖最长均线周期。

    Returns:
        按周升序的周线字典列表，字段为 ``week_end``、``trading_days``、``open``、``high``、``low``、
        ``close``、``turnover_billion`` 与 ``ma10/ma20/ma40``；没有输入时返回空列表。

    Raises:
        ValueError: 当 ``count`` 不是正数时抛出。
    """
    if count <= 0:
        raise ValueError("周线根数必须为正数")
    groups: list[list[DailyBarInput]] = []
    current_key: tuple[int, int] | None = None
    for bar in bars:
        iso = bar.trade_date.isocalendar()
        key = (iso[0], iso[1])
        if key != current_key:
            groups.append([])
            current_key = key
        groups[-1].append(bar)

    closes = [group[-1].close for group in groups]
    result: list[dict[str, Any]] = []
    for index in range(max(0, len(groups) - count), len(groups)):
        group = groups[index]
        opens = [item.open for item in group if item.open is not None]
        highs = [item.high if item.high is not None else item.close for item in group]
        lows = [item.low if item.low is not None else item.close for item in group]
        turnovers = [item.turnover for item in group]
        turnover = (
            None
            if any(value is None for value in turnovers)
            else round(sum(value for value in turnovers if value is not None) / 1e8, 1)
        )
        moving = {
            f"ma{period}": (
                round(sum(closes[index - period + 1 : index + 1]) / period, 2)
                if index + 1 >= period
                else None
            )
            for period in WEEKLY_MA_PERIODS
        }
        result.append(
            {
                "week_end": group[-1].trade_date.isoformat(),
                "trading_days": len(group),
                "open": round(opens[0], 2) if opens else None,
                "high": round(max(highs), 2),
                "low": round(min(lows), 2),
                "close": round(group[-1].close, 2),
                "turnover_billion": turnover,
                **moving,
            }
        )
    return result
