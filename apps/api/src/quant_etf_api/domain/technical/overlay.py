"""K 线叠加所需的技术结构汇总，与正式因子模板共用同一套判定。"""

from __future__ import annotations

from dataclasses import dataclass

from quant_etf_api.domain.technical.levels import (
    LevelParams,
    LevelState,
    compute_levels,
    level_outputs,
)
from quant_etf_api.domain.technical.patterns import PatternEvent, PatternParams, detect_patterns
from quant_etf_api.domain.technical.series import PriceSeries, confirmed_pivots, window_start
from quant_etf_api.domain.technical.trendlines import (
    TrendlineParams,
    TrendlineState,
    fit_trendline,
    trendline_outputs,
)


@dataclass(frozen=True)
class OverlayParams:
    """叠加计算参数，缺省值与对应因子模板默认参数一致。

    Attributes:
        trend_window: 趋势线固定窗口（交易日）。
        level_window: 水平区域与形态事件固定窗口（交易日）。
        span: 摆动点左右跨度。
        trend_tolerance_pct: 趋势线触线容差（%）。
        level_tolerance_pct: 水平区域与形态容差（%）。
        break_pct: 破位与穿越幅度（%）。
        min_touches: 趋势线有效所需触点数。
        event_window: 形态事件保持的 K 线数。
    """

    trend_window: int = 120
    level_window: int = 250
    span: int = 5
    trend_tolerance_pct: float = 1.0
    level_tolerance_pct: float = 1.5
    break_pct: float = 2.0
    min_touches: int = 3
    event_window: int = 10

    def trendline(self, direction: str) -> TrendlineParams:
        """返回指定方向的趋势线参数。"""
        return TrendlineParams(
            direction=direction,
            window=self.trend_window,
            span=self.span,
            tolerance_pct=self.trend_tolerance_pct,
            break_pct=self.break_pct,
            min_touches=self.min_touches,
        )

    def levels(self) -> LevelParams:
        """返回水平区域参数。"""
        return LevelParams(
            window=self.level_window,
            span=self.span,
            tolerance_pct=self.level_tolerance_pct,
            break_pct=self.break_pct,
        )

    def patterns(self) -> PatternParams:
        """返回形态事件参数。"""
        return PatternParams(
            window=self.level_window,
            span=self.span,
            tolerance_pct=self.level_tolerance_pct,
            break_pct=self.break_pct,
            event_window=self.event_window,
        )

    @property
    def required_bars(self) -> int:
        """计算目标日所需的最少 K 线根数。"""
        return max(self.trend_window, self.level_window)


@dataclass(frozen=True)
class TechnicalOverlay:
    """目标日 t 的技术结构汇总。

    Attributes:
        t: 目标日下标。
        up: 上升趋势线状态。
        down: 下降趋势线状态。
        up_outputs: 上升趋势线数值分量。
        down_outputs: 下降趋势线数值分量。
        levels: 水平区域状态。
        level_outputs: 水平区域数值分量。
        pivot_highs: 水平窗口内已确认的摆动高点下标。
        pivot_lows: 水平窗口内已确认的摆动低点下标。
        events: 形态事件类型到事件（未触发为 None）的映射。
    """

    t: int
    up: TrendlineState | None
    down: TrendlineState | None
    up_outputs: dict[str, float] | None
    down_outputs: dict[str, float] | None
    levels: LevelState | None
    level_outputs: dict[str, float | None] | None
    pivot_highs: tuple[int, ...]
    pivot_lows: tuple[int, ...]
    events: dict[str, PatternEvent | None]


def build_overlay(series: PriceSeries, t: int, params: OverlayParams) -> TechnicalOverlay:
    """汇总目标日 t 的趋势线、水平区域、摆动点与形态事件。

    窗口数据不足的部分返回空（None 或空集合），不抛异常。

    Args:
        series: 价格序列。
        t: 目标日下标。
        params: 叠加参数。

    Returns:
        技术结构汇总。
    """
    up = fit_trendline(series, t, params.trendline("up"))
    down = fit_trendline(series, t, params.trendline("down"))
    levels = compute_levels(series, t, params.levels())
    start = window_start(t, params.level_window)
    if start is None:
        start = window_start(t, min(params.trend_window, t + 1)) or 0
    pivot_highs, pivot_lows = series.pivots(params.span)
    pattern_params = params.patterns()
    trend_for_patterns = fit_trendline(series, t, pattern_params.trendline_params())
    events = detect_patterns(series, t, pattern_params, levels=levels, trend=trend_for_patterns)
    return TechnicalOverlay(
        t=t,
        up=up,
        down=down,
        up_outputs=trendline_outputs(series, up) if up else None,
        down_outputs=trendline_outputs(series, down) if down else None,
        levels=levels,
        level_outputs=level_outputs(series, levels) if levels else None,
        pivot_highs=tuple(confirmed_pivots(pivot_highs, start, t, params.span)),
        pivot_lows=tuple(confirmed_pivots(pivot_lows, start, t, params.span)),
        events=events or {},
    )
