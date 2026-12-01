"""由已确认摆动点构造的斜向趋势线状态。

口径：
- 上升线连接摆动低点（后点高于前点），下降线连接摆动高点（后点低于前点），均在对数价格上连线，
  斜率因此可直接换算为日均百分比。
- 选线取最近的结构：后锚点 b 从最近的已确认摆动点向前找，前锚点 a 从 b 之前向前找，第一组
  使 a、b 之间所有最低价（下降线为最高价）没有越线超过容差的组合即为当前趋势线。
- 触点：与线的偏离在容差内的已确认摆动点，两个锚点也算触点。b 之后的触点只统计到破位之前；
  a 之前的摆动点沿延长线向前统计，直到遇到越线（区间价格穿越延长线超过容差）为止，使新出现的
  第三点与更早的两点共线时同样计为三触点。摆动点需要右侧 span 根 K 线确认，价格离开触点后才计入。
- 破位：b 之后第一根收盘价越线超过 break_pct 的 K 线；破位后的摆动点不再计入触点。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from quant_etf_api.domain.technical.series import PriceSeries, confirmed_pivots, window_start

DIRECTIONS = ("up", "down")
TRENDLINE_OUTPUTS = (
    "slope_pct_per_day",
    "distance_pct",
    "touch_count",
    "bars_since_touch",
    "valid",
    "broken",
)


@dataclass(frozen=True)
class TrendlineParams:
    """趋势线判定参数。

    Attributes:
        direction: up（连接摆动低点）或 down（连接摆动高点）。
        window: 固定尾部窗口长度（交易日）。
        span: 摆动点左右跨度。
        tolerance_pct: 触线与越线容差（%）。
        break_pct: 收盘破位幅度（%）。
        min_touches: 判定有效所需的最少触点数（含两个锚点）。
    """

    direction: str = "up"
    window: int = 120
    span: int = 5
    tolerance_pct: float = 1.0
    break_pct: float = 2.0
    min_touches: int = 3

    def __post_init__(self) -> None:
        """校验参数。

        Raises:
            ValueError: 参数越界。
        """
        if self.direction not in DIRECTIONS:
            raise ValueError("趋势线方向必须是 up 或 down")
        if self.span < 1 or self.window < 4 * self.span + 2:
            raise ValueError("趋势线窗口至少需要容纳两个摆动点")
        if self.tolerance_pct <= 0 or self.break_pct <= 0:
            raise ValueError("容差与破位幅度必须为正")
        if self.min_touches < 2:
            raise ValueError("最少触点数不得小于 2")


@dataclass(frozen=True)
class TrendlineState:
    """目标日 t 的趋势线状态。

    Attributes:
        direction: up / down。
        anchor_a: 前锚点下标。
        anchor_b: 后锚点下标。
        intercept: 前锚点处的对数价格。
        slope: 每根 K 线的对数价格斜率。
        touches: 触点下标（升序，含两个锚点）。
        break_idx: 破位下标；未破位为 None。
        valid: 触点数是否达到 min_touches。
        t: 目标日下标。
    """

    direction: str
    anchor_a: int
    anchor_b: int
    intercept: float
    slope: float
    touches: tuple[int, ...]
    break_idx: int | None
    valid: bool
    t: int

    def log_value(self, idx: int) -> float:
        """返回下标 idx 处趋势线的对数价格。"""
        return self.intercept + self.slope * (idx - self.anchor_a)

    def value(self, idx: int) -> float:
        """返回下标 idx 处趋势线的价格。"""
        return math.exp(self.log_value(idx))

    @property
    def broken(self) -> bool:
        """是否已在 t 日及之前破位。"""
        return self.break_idx is not None


def _segment_ok(
    series: PriceSeries,
    a: int,
    b: int,
    slope: float,
    sign: int,
    tol: float,
    *,
    anchor: int | None = None,
) -> bool:
    """检查区间 (a, b) 内没有价格越线超过容差。

    Args:
        series: 价格序列。
        a: 区间左端点。
        b: 区间右端点。
        slope: 对数斜率。
        sign: 上升线 +1（检查最低价不低于线），下降线 -1（检查最高价不高于线）。
        tol: 对数容差。
        anchor: 直线经过的锚点下标（取该点价格为截距），缺省为 a。

    Returns:
        区间内是否无越线。
    """
    if b - a < 2:
        return True
    prices = series.log_lows if sign > 0 else series.log_highs
    origin = a if anchor is None else anchor
    base = prices[origin]
    line_a = base + slope * (a - origin)
    line_b = base + slope * (b - origin)
    if sign > 0:
        # 上升线在区间内单调上升：区间最低价不低于右端线值减容差必然合格，低于左端线值减容差必然越线
        low = math.log(series.range_min("lows", a + 1, b - 1))
        if low >= line_b - tol:
            return True
        if low < line_a - tol:
            return False
    else:
        high = math.log(series.range_max("highs", a + 1, b - 1))
        if high <= line_b + tol:
            return True
        if high > line_a + tol:
            return False
    for j in range(a + 1, b):
        line = base + slope * (j - origin)
        if sign * (prices[j] - line) < -tol:
            return False
    return True


def fit_trendline(series: PriceSeries, t: int, params: TrendlineParams) -> TrendlineState | None:
    """计算目标日 t 的趋势线状态。

    Args:
        series: 价格序列。
        t: 目标日下标。
        params: 判定参数。

    Returns:
        趋势线状态；窗口数据不足或找不到合格锚点组合时返回 None。
    """
    start = window_start(t, params.window)
    if start is None:
        return None
    sign = 1 if params.direction == "up" else -1
    pivot_highs, pivot_lows = series.pivots(params.span)
    candidates = confirmed_pivots(pivot_lows if sign > 0 else pivot_highs, start, t, params.span)
    prices = series.log_lows if sign > 0 else series.log_highs
    tol = math.log1p(params.tolerance_pct / 100.0)
    break_tol = math.log1p(params.break_pct / 100.0)
    for bi in range(len(candidates) - 1, 0, -1):
        b = candidates[bi]
        for ai in range(bi - 1, -1, -1):
            a = candidates[ai]
            if sign * (prices[b] - prices[a]) <= 0:
                continue
            slope = (prices[b] - prices[a]) / (b - a)
            if not _segment_ok(series, a, b, slope, sign, tol):
                continue
            return _build_state(
                series,
                t,
                params,
                candidates[:ai],
                candidates[bi + 1 :],
                a,
                b,
                slope,
                tol,
                break_tol,
            )
    return None


def _build_state(
    series: PriceSeries,
    t: int,
    params: TrendlineParams,
    earlier_pivots: list[int],
    later_pivots: list[int],
    a: int,
    b: int,
    slope: float,
    tol: float,
    break_tol: float,
) -> TrendlineState:
    """在选定锚点后统计破位与触点。

    Args:
        series: 价格序列。
        t: 目标日下标。
        params: 判定参数。
        earlier_pivots: a 之前的已确认同类摆动点（升序）。
        later_pivots: b 之后的已确认同类摆动点。
        a: 前锚点。
        b: 后锚点。
        slope: 对数斜率。
        tol: 对数触线容差。
        break_tol: 对数破位幅度。

    Returns:
        趋势线状态。
    """
    sign = 1 if params.direction == "up" else -1
    prices = series.log_lows if sign > 0 else series.log_highs
    intercept = prices[a]
    break_idx: int | None = None
    for j in range(b + 1, t + 1):
        line = intercept + slope * (j - a)
        if sign * (series.log_closes[j] - line) < -break_tol:
            break_idx = j
            break
    touches = [a, b]
    first = a
    for c in reversed(earlier_pivots):
        if not _segment_ok(series, c, first, slope, sign, tol, anchor=a):
            break
        line = intercept + slope * (c - a)
        deviation = sign * (prices[c] - line)
        if deviation < -tol:
            break
        if deviation <= tol:
            touches.insert(0, c)
            first = c
    for c in later_pivots:
        if break_idx is not None and c >= break_idx:
            break
        line = intercept + slope * (c - a)
        if abs(prices[c] - line) <= tol:
            touches.append(c)
    return TrendlineState(
        direction=params.direction,
        anchor_a=a,
        anchor_b=b,
        intercept=intercept,
        slope=slope,
        touches=tuple(touches),
        break_idx=break_idx,
        valid=len(touches) >= params.min_touches,
        t=t,
    )


def trendline_outputs(series: PriceSeries, state: TrendlineState) -> dict[str, float]:
    """把趋势线状态换算为数值输出分量。

    Args:
        series: 价格序列。
        state: 目标日趋势线状态。

    Returns:
        分量名到数值的映射，键见 TRENDLINE_OUTPUTS。
    """
    t = state.t
    return {
        "slope_pct_per_day": math.expm1(state.slope) * 100.0,
        "distance_pct": (series.closes[t] / state.value(t) - 1.0) * 100.0,
        "touch_count": float(len(state.touches)),
        "bars_since_touch": float(t - state.touches[-1]),
        "valid": 1.0 if state.valid else 0.0,
        "broken": 1.0 if state.broken else 0.0,
    }
