"""海外日频数据对齐到 A 股可见交易日（纯规则）。

美股、美债、外汇等海外观测的原始日期是美国 / 纽约日期，收盘发生在北京时间夜间至凌晨，
A 股当日收盘决策时还看不到。按原始日期入库会让 A 股当日因子读到当晚才产生的数据（前视），
因此按「A 股交易日 D 取原始日期严格早于 D 的最新一条」入库：

- 美国周五收盘 → 下周一（或节后首个 A 股交易日）可见；A 股长假期间的多个海外交易日只留
  节后开盘前能看到的最后一条；
- 美国休市而 A 股开市的日子沿用上一条海外观测（当日没有新信息），序列在 A 股日历上连续；
- 只有确认不会再有更晚的原始观测落入 D 之前时才输出：上游已有不早于 D 的观测，或 D 之前
  最新观测不早于 D 的上一个 A 股交易日（正常的隔夜更新）。上游尚未发布前一晚数据时，D
  留待下次同步，避免把旧值永久写成 D 的值；
- 最新观测距 D 超过 ``MAX_CARRY_DAYS`` 个自然日时不输出（上游停更不被前值掩盖）。
"""

from __future__ import annotations

import bisect
from collections.abc import Iterable, Sequence
from dataclasses import replace
from datetime import date

from quant_etf_api.domain.market_data.indicators import MarketIndicatorPoint

#: 沿用前值的最长自然日跨度（覆盖 A 股春节 / 国庆长假与美国三天周末叠加节日）
MAX_CARRY_DAYS = 12


def align_to_cn_visible_day(
    points: Iterable[MarketIndicatorPoint],
    trading_days: Sequence[date],
) -> list[MarketIndicatorPoint]:
    """把海外原始日期的观测对齐到 A 股可见交易日。

    Args:
        points: 原始日期为海外日期的观测点（可含多个指标）。
        trading_days: A 股交易日（升序），截止到本次允许写入的最晚日期。

    Returns:
        ``trade_date`` 为 A 股交易日的观测点，按 (日期, 代码) 排序；每个指标每个交易日至多一条。
    """
    by_code: dict[str, dict[date, MarketIndicatorPoint]] = {}
    for point in points:
        by_code.setdefault(point.indicator_code, {})[point.trade_date] = point
    aligned: list[MarketIndicatorPoint] = []
    for observations in by_code.values():
        raw_dates = sorted(observations)
        for position, day in enumerate(trading_days):
            cut = bisect.bisect_left(raw_dates, day)
            if cut == 0:
                continue
            latest = raw_dates[cut - 1]
            if (day - latest).days > MAX_CARRY_DAYS:
                continue
            has_later = cut < len(raw_dates)
            overnight = position > 0 and latest >= trading_days[position - 1]
            if has_later or overnight:
                aligned.append(replace(observations[latest], trade_date=day))
    return sorted(aligned, key=lambda p: (p.trade_date, p.indicator_code))
