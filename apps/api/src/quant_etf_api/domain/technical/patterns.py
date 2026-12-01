"""有先后顺序的形态与事件链。

每个事件给出形成下标、确认下标、参与摆动点与关键价位。目标日 t 的状态为 1 的条件是：
确认发生在最近 event_window 根 K 线内（t - confirm < event_window），且失效条件尚未触发。

- 两个区域类事件只看最近一次被穿越的区域（与 price_level 的 role_state 同一区域）。
- breakout_retest_hold：区域被向上穿越后，最低价回到中心价上方容差内（回踩），之后某日收盘
  高于中心价且高于回踩日收盘（站稳）；失效：收盘回到中心价之下。取最近一次回踩判定。
- support_break_reclaim：区域被向下穿越后，收盘重新回到中心价之上；失效：收盘再次低于中心价。
- pullback_hold：有效且未破位的上升趋势线上，最低价进入线上方容差内（回踩，后锚点本身也算），
  之后某日收盘高于当日线值且高于回踩日收盘；失效：趋势线破位或失效。取最近一次回踩判定。
- double_top_confirmed / double_bottom_confirmed：两个同类已确认摆动点价差不超过容差、间隔
  不少于 2×span，且两点之间没有更极端的价格；收盘越过颈线（两点之间的最低价 / 最高价）
  break_pct 以上时确认，确认日不早于第二个摆动点的确认日；颈线穿越前收盘越过双顶 / 双底
  极值则形态作废；失效：收盘回到颈线另一侧。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from quant_etf_api.domain.technical.levels import LevelParams, LevelState, compute_levels
from quant_etf_api.domain.technical.series import PriceSeries, confirmed_pivots, window_start
from quant_etf_api.domain.technical.trendlines import (
    TrendlineParams,
    TrendlineState,
    fit_trendline,
)

PATTERN_OUTPUTS = (
    "pullback_hold",
    "breakout_retest_hold",
    "support_break_reclaim",
    "double_top_confirmed",
    "double_bottom_confirmed",
)

# 形态事件中引用的上升趋势线固定要求第三点确认
PATTERN_TRENDLINE_MIN_TOUCHES = 3


@dataclass(frozen=True)
class PatternParams:
    """形态事件判定参数。

    Attributes:
        window: 固定尾部窗口长度（交易日）。
        span: 摆动点左右跨度。
        tolerance_pct: 回踩、等高与触达容差（%）。
        break_pct: 穿越与颈线确认幅度（%）。
        event_window: 确认后状态保持的 K 线数。
    """

    window: int = 250
    span: int = 5
    tolerance_pct: float = 1.5
    break_pct: float = 2.0
    event_window: int = 10

    def __post_init__(self) -> None:
        """校验参数。

        Raises:
            ValueError: 参数越界。
        """
        if self.span < 1 or self.window < 4 * self.span + 2:
            raise ValueError("形态窗口至少需要容纳两个摆动点")
        if self.tolerance_pct <= 0 or self.break_pct <= 0:
            raise ValueError("容差与穿越幅度必须为正")
        if self.event_window < 1:
            raise ValueError("事件保持窗口必须不小于 1")

    def level_params(self) -> LevelParams:
        """返回同口径的水平区域参数。"""
        return LevelParams(
            window=self.window,
            span=self.span,
            tolerance_pct=self.tolerance_pct,
            break_pct=self.break_pct,
        )

    def trendline_params(self) -> TrendlineParams:
        """返回同口径的上升趋势线参数。"""
        return TrendlineParams(
            direction="up",
            window=self.window,
            span=self.span,
            tolerance_pct=self.tolerance_pct,
            break_pct=self.break_pct,
            min_touches=PATTERN_TRENDLINE_MIN_TOUCHES,
        )


@dataclass(frozen=True)
class PatternEvent:
    """一次已确认的形态事件。

    Attributes:
        kind: 事件类型，见 PATTERN_OUTPUTS。
        formed_idx: 形成起点下标（穿越日、首个摆动点或回踩所在趋势线锚点）。
        confirm_idx: 确认下标。
        level: 关键价位（区域中心、颈线或确认日趋势线值）。
        pivots: 参与的摆动点或回踩下标。
    """

    kind: str
    formed_idx: int
    confirm_idx: int
    level: float
    pivots: tuple[int, ...]


def _active(confirm_idx: int, t: int, event_window: int) -> bool:
    """确认是否仍在保持窗口内。"""
    return t - confirm_idx < event_window


def _breakout_retest_hold(
    series: PriceSeries, t: int, levels: LevelState, params: PatternParams
) -> PatternEvent | None:
    """突破后回踩站稳（只看最近一次被穿越的区域）。"""
    zone = levels.crossed
    if zone is None or zone.cross_dir <= 0 or zone.last_cross_idx is None:
        return None
    if series.closes[t] <= zone.center:
        return None
    cross = zone.last_cross_idx
    touch = zone.center * (1.0 + params.tolerance_pct / 100.0)
    retest = next((r for r in range(t, cross, -1) if series.lows[r] <= touch), None)
    if retest is None:
        return None
    bar = max(zone.center, series.closes[retest])
    confirm = next((k for k in range(retest + 1, t + 1) if series.closes[k] > bar), None)
    if confirm is None or not _active(confirm, t, params.event_window):
        return None
    return PatternEvent("breakout_retest_hold", cross, confirm, zone.center, (*zone.pivots, retest))


def _support_break_reclaim(
    series: PriceSeries, t: int, levels: LevelState, params: PatternParams
) -> PatternEvent | None:
    """跌破支撑后重新收回（只看最近一次被穿越的区域）。"""
    zone = levels.crossed
    if zone is None or zone.cross_dir >= 0 or zone.last_cross_idx is None:
        return None
    if series.closes[t] <= zone.center:
        return None
    cross = zone.last_cross_idx
    reclaim = next((k for k in range(cross + 1, t + 1) if series.closes[k] > zone.center), None)
    if reclaim is None or not _active(reclaim, t, params.event_window):
        return None
    return PatternEvent("support_break_reclaim", cross, reclaim, zone.center, zone.pivots)


def _pullback_hold(
    series: PriceSeries, t: int, trend: TrendlineState | None, params: PatternParams
) -> PatternEvent | None:
    """有效上升趋势线回踩后站稳。"""
    if trend is None or not trend.valid or trend.broken:
        return None
    tol = math.log1p(params.tolerance_pct / 100.0)
    retest = next(
        (r for r in range(t, trend.anchor_a, -1) if series.log_lows[r] - trend.log_value(r) <= tol),
        None,
    )
    if retest is None:
        return None
    confirm = next(
        (
            k
            for k in range(retest + 1, t + 1)
            if series.closes[k] > max(trend.value(k), series.closes[retest])
        ),
        None,
    )
    if confirm is None or not _active(confirm, t, params.event_window):
        return None
    return PatternEvent(
        "pullback_hold", trend.anchor_a, confirm, trend.value(t), (*trend.touches, retest)
    )


def _double_extreme(
    series: PriceSeries, t: int, start: int, params: PatternParams, top: bool
) -> PatternEvent | None:
    """双顶（top=True）或双底的颈线确认。"""
    pivot_highs, pivot_lows = series.pivots(params.span)
    pivots = confirmed_pivots(pivot_highs if top else pivot_lows, start, t, params.span)
    prices = series.highs if top else series.lows
    kind = "double_top_confirmed" if top else "double_bottom_confirmed"
    for i2 in range(len(pivots) - 1, 0, -1):
        p2 = pivots[i2]
        for i1 in range(i2 - 1, -1, -1):
            p1 = pivots[i1]
            if p2 - p1 < 2 * params.span:
                continue
            if abs(prices[p2] / prices[p1] - 1.0) * 100.0 > params.tolerance_pct:
                continue
            event = _confirm_double(series, t, p1, p2, params, top)
            if event is not None:
                return PatternEvent(kind, p1, event[0], event[1], (p1, p2))
    return None


def _confirm_double(
    series: PriceSeries, t: int, p1: int, p2: int, params: PatternParams, top: bool
) -> tuple[int, float] | None:
    """校验一对等高（等低）摆动点并寻找颈线确认。

    Returns:
        (确认下标, 颈线价)；未确认、已作废或已过保持窗口时返回 None。
    """
    if top:
        extreme = max(series.highs[p1], series.highs[p2])
        if series.range_max("highs", p1 + 1, p2 - 1) > extreme:
            return None
        neck = series.range_min("lows", p1 + 1, p2 - 1)
        trigger = neck * (1.0 - params.break_pct / 100.0)
        if p2 + 1 > t or series.range_min("closes", p2 + 1, t) >= trigger:
            return None
    else:
        extreme = min(series.lows[p1], series.lows[p2])
        if series.range_min("lows", p1 + 1, p2 - 1) < extreme:
            return None
        neck = series.range_max("highs", p1 + 1, p2 - 1)
        trigger = neck * (1.0 + params.break_pct / 100.0)
        if p2 + 1 > t or series.range_max("closes", p2 + 1, t) <= trigger:
            return None
    breakout: int | None = None
    for k in range(p2 + 1, t + 1):
        close = series.closes[k]
        if (top and close > extreme) or (not top and close < extreme):
            return None
        if (top and close < trigger) or (not top and close > trigger):
            breakout = k
            break
    if breakout is None:
        return None
    confirm = max(breakout, p2 + params.span)
    if confirm > t or not _active(confirm, t, params.event_window):
        return None
    close_t = series.closes[t]
    if (top and close_t >= neck) or (not top and close_t <= neck):
        return None
    return confirm, neck


def detect_patterns(
    series: PriceSeries,
    t: int,
    params: PatternParams,
    *,
    levels: LevelState | None = None,
    trend: TrendlineState | None = None,
) -> dict[str, PatternEvent | None] | None:
    """检测目标日 t 仍处于保持窗口内的全部形态事件。

    Args:
        series: 价格序列。
        t: 目标日下标。
        params: 判定参数。
        levels: 同口径的水平区域状态（缺省时按 params 计算）。
        trend: 同口径的上升趋势线状态（缺省时按 params 计算）。

    Returns:
        事件类型到事件（未触发为 None）的映射；窗口数据不足时返回 None。
    """
    start = window_start(t, params.window)
    if start is None:
        return None
    level_state = levels if levels is not None else compute_levels(series, t, params.level_params())
    trend_state = (
        trend if trend is not None else fit_trendline(series, t, params.trendline_params())
    )
    if level_state is None:
        return None
    return {
        "pullback_hold": _pullback_hold(series, t, trend_state, params),
        "breakout_retest_hold": _breakout_retest_hold(series, t, level_state, params),
        "support_break_reclaim": _support_break_reclaim(series, t, level_state, params),
        "double_top_confirmed": _double_extreme(series, t, start, params, top=True),
        "double_bottom_confirmed": _double_extreme(series, t, start, params, top=False),
    }
