"""技术结构算法（domain/technical）与对应因子模板的回归测试。"""

from __future__ import annotations

import math
import random
from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from quant_etf_api.domain.technical.levels import LevelParams, compute_levels, level_outputs
from quant_etf_api.domain.technical.levels import role_state as level_role_state
from quant_etf_api.domain.technical.overlay import OverlayParams, build_overlay
from quant_etf_api.domain.technical.patterns import PatternParams, detect_patterns
from quant_etf_api.domain.technical.regime import round_number_distance_pct, trend_regime
from quant_etf_api.domain.technical.series import PriceSeries
from quant_etf_api.domain.technical.trendlines import (
    TrendlineParams,
    fit_trendline,
    trendline_outputs,
)
from quant_etf_api.factors.base import FactorContext
from quant_etf_api.factors.builtins import technical_structure
from quant_etf_api.factors.catalog import get_factor_template_registry

# ── 合成序列 ────────────────────────────────────────────────────────


def _trend_series(
    n: int, dips: dict[int, float], *, slope: float = 0.002, crash_from: int | None = None
) -> PriceSeries:
    """构造沿对数直线上升、在 dips 处精确回踩的序列。

    非回踩日最低价比趋势线高 3%（回踩日前后 2 根内线性过渡），保证只有回踩日是摆动低点。

    Args:
        n: 长度。
        dips: 回踩下标 → 回踩最低价相对趋势线的倍数（1.0 为精确触线）。
        slope: 每日对数斜率。
        crash_from: 从该下标起最低价与收盘价降到趋势线的 0.9 倍。

    Returns:
        价格序列。
    """
    lows: list[float] = []
    for i in range(n):
        line = 100.0 * math.exp(slope * i)
        if crash_from is not None and i >= crash_from:
            lows.append(line * 0.9)
            continue
        if i in dips:
            lows.append(line * dips[i])
            continue
        dist = min(abs(i - d) for d in dips)
        lows.append(line * (1.0 + 0.03 * min(1.0, dist / 2.0)))
    closes = [v * 1.005 for v in lows]
    highs = [v * 1.01 for v in lows]
    return PriceSeries(highs, lows, closes)


def _path_series(points: list[tuple[int, float]]) -> PriceSeries:
    """按 (下标, 收盘价) 折线插值构造序列，最高 / 最低价为收盘价 ±0.5%。"""
    closes: list[float] = []
    for (i0, v0), (i1, v1) in zip(points, points[1:]):
        for i in range(i0, i1):
            closes.append(v0 + (v1 - v0) * (i - i0) / (i1 - i0))
    closes.append(points[-1][1])
    return PriceSeries([c * 1.005 for c in closes], [c * 0.995 for c in closes], closes)


def _random_series(n: int, seed: int) -> PriceSeries:
    """构造带随机高低价的随机游走序列。"""
    rng = random.Random(seed)
    closes = [3000.0]
    for _ in range(n - 1):
        closes.append(closes[-1] * math.exp(rng.gauss(0.0002, 0.013)))
    highs = [c * (1 + abs(rng.gauss(0, 0.006))) for c in closes]
    lows = [c * (1 - abs(rng.gauss(0, 0.006))) for c in closes]
    return PriceSeries(highs, lows, closes)


def _prefix(series: PriceSeries, t: int) -> PriceSeries:
    """截断到 t（含）的序列。"""
    return PriceSeries(series.highs[: t + 1], series.lows[: t + 1], series.closes[: t + 1])


# ── 摆动点 ──────────────────────────────────────────────────────────


class TestPivots:
    def test_ties_take_rightmost_and_need_full_span(self) -> None:
        """并列平台取最右一根；首尾不足 span 根的位置不判定。"""
        highs = [1, 2, 3, 5, 5, 3, 2, 1, 1]
        lows = [h - 0.5 for h in highs]
        series = PriceSeries([float(v) for v in highs], lows, [float(v) for v in highs])
        pivot_highs, _ = series.pivots(2)
        assert pivot_highs == [4]

    def test_invalid_prices_rejected(self) -> None:
        """非正价格直接拒绝，不静默替代。"""
        with pytest.raises(ValueError):
            PriceSeries([1.0, 0.0], [1.0, 1.0], [1.0, 1.0])


# ── 趋势线 ──────────────────────────────────────────────────────────


class TestTrendline:
    def test_three_touch_up_line(self) -> None:
        """三个精确回踩点：斜率、触点数、有效状态与距离。"""
        series = _trend_series(130, {30: 1.0, 60: 1.0, 90: 1.0})
        state = fit_trendline(series, 129, TrendlineParams())
        assert state is not None
        assert state.touches == (30, 60, 90)
        assert state.valid and not state.broken
        out = trendline_outputs(series, state)
        assert out["slope_pct_per_day"] == pytest.approx(math.expm1(0.002) * 100, rel=1e-9)
        assert out["distance_pct"] == pytest.approx((1.03 * 1.005 - 1) * 100, rel=1e-6)
        assert out["touch_count"] == 3.0
        assert out["bars_since_touch"] == 39.0

    def test_third_point_not_confirmed_until_span_passes(self) -> None:
        """第三个回踩点在右侧 span 根 K 线之前不计入（无未来函数）。"""
        series = _trend_series(130, {30: 1.0, 60: 1.0, 90: 1.0})
        early = fit_trendline(series, 94, TrendlineParams(window=90))
        assert early is not None and early.touches == (30, 60)
        assert not early.valid
        late = fit_trendline(series, 95, TrendlineParams(window=90))
        assert late is not None and len(late.touches) == 3

    def test_break_marks_broken(self) -> None:
        """收盘跌破趋势线超过 break_pct：broken=1，破位前触点保留。"""
        series = _trend_series(130, {30: 1.0, 60: 1.0, 90: 1.0}, crash_from=110)
        state = fit_trendline(series, 113, TrendlineParams(window=100))
        assert state is not None
        assert state.break_idx == 110
        assert trendline_outputs(series, state)["broken"] == 1.0
        assert state.touches == (30, 60, 90)

    @pytest.mark.parametrize(("offset", "expected"), [(1.0099, 3), (1.0101, 2)])
    def test_tolerance_boundary(self, offset: float, expected: int) -> None:
        """回踩点偏离恰在容差内外时触点数不同。"""
        series = _trend_series(130, {30: 1.0, 60: 1.0, 90: offset})
        state = fit_trendline(series, 129, TrendlineParams())
        assert state is not None
        assert len(state.touches) == expected

    def test_down_line_uses_pivot_highs(self) -> None:
        """下降线连接逐步降低的摆动高点。"""
        up = _trend_series(130, {30: 1.0, 60: 1.0, 90: 1.0})
        # 取倒数把上升线回踩镜像成下降线反抽
        highs = [1e4 / v for v in up.lows]
        lows = [1e4 / v for v in up.highs]
        closes = [1e4 / v for v in up.closes]
        series = PriceSeries(highs, lows, closes)
        state = fit_trendline(series, 129, TrendlineParams(direction="down"))
        assert state is not None
        assert state.touches == (30, 60, 90)
        assert trendline_outputs(series, state)["slope_pct_per_day"] < 0

    def test_insufficient_window_returns_none(self) -> None:
        """数据不足一个窗口时不出结构。"""
        series = _trend_series(100, {30: 1.0, 60: 1.0})
        assert fit_trendline(series, 99, TrendlineParams(window=120)) is None


# ── 水平区域与角色互换 ────────────────────────────────────────────────

_ROLE_PATH = [
    (0, 100.0),
    (20, 110.0),
    (40, 100.0),
    (60, 110.0),
    (80, 100.0),
    (100, 120.0),
    (110, 120.0),
    (121, 109.0),
    (130, 109.0),
    (140, 100.0),
]


class TestLevels:
    @pytest.mark.parametrize(("t", "expected"), [(105, 1), (130, 0), (140, -1)])
    def test_role_state_transitions(self, t: int, expected: int) -> None:
        """上穿阻挡后 +1；回落到中心价下方未达穿越幅度为 0；再下穿为 -1。"""
        series = _path_series(_ROLE_PATH)
        state = compute_levels(series, t, LevelParams(window=100))
        assert state is not None and state.crossed is not None
        # 回落平台的摆动高点（109×1.005）可能并入原阻挡区域，中心价仍在 110 附近
        assert state.crossed.center == pytest.approx(110.3, abs=0.3)
        assert level_role_state(series, state) == expected

    def test_breakout_distance_and_touches(self) -> None:
        """突破后穿越幅度相对原阻挡中心价计算，阻挡触达两次。"""
        series = _path_series(_ROLE_PATH)
        state = compute_levels(series, 105, LevelParams(window=100))
        assert state is not None
        out = level_outputs(series, state)
        assert out["breakout_distance_pct"] == pytest.approx((120 / 110.55 - 1) * 100, rel=1e-9)
        assert state.crossed is not None and state.crossed.touches == 2
        assert out["role_state"] == 1.0

    def test_nearest_support_and_resistance(self) -> None:
        """区间震荡中：下方最近支撑、上方最近阻挡。"""
        series = _path_series(_ROLE_PATH[:6])
        state = compute_levels(series, 88, LevelParams(window=80))
        assert state is not None
        out = level_outputs(series, state)
        assert state.support is not None and state.support.center == pytest.approx(99.5)
        assert state.resistance is not None and state.resistance.center == pytest.approx(110.55)
        assert out["support_touches"] >= 2
        assert out["resistance_distance_pct"] == pytest.approx((110.55 / 108 - 1) * 100)


# ── 形态事件 ────────────────────────────────────────────────────────


class TestPatterns:
    def test_breakout_retest_hold(self) -> None:
        """突破阻挡、回踩到区域容差内、再收复回踩日收盘后为 1。"""
        series = _path_series(
            [
                (0, 100.0),
                (20, 110.0),
                (40, 100.0),
                (60, 110.0),
                (80, 100.0),
                (100, 120.0),
                (106, 111.5),
                (112, 118.0),
            ]
        )
        params = PatternParams(window=100)
        assert detect_patterns(series, 106, params)["breakout_retest_hold"] is None  # type: ignore[index]
        events = detect_patterns(series, 112, params)
        assert events is not None
        event = events["breakout_retest_hold"]
        # 回踩形成的摆动低点并入原阻挡区域，中心价略有上移
        assert event is not None and 110.5 < event.level < 111.0
        assert 106 in event.pivots
        assert event.confirm_idx == 108

    def test_double_top_confirmed_and_expires(self) -> None:
        """双顶跌破颈线确认后为 1，超过保持窗口后归 0。"""
        series = _path_series(
            [(0, 100.0), (40, 100.0), (60, 110.0), (80, 100.0), (100, 110.0), (130, 87.5)]
        )
        params = PatternParams(window=100, event_window=10)
        assert detect_patterns(series, 110, params)["double_top_confirmed"] is None  # type: ignore[index]
        confirmed = detect_patterns(series, 120, params)
        assert confirmed is not None
        event = confirmed["double_top_confirmed"]
        assert event is not None
        assert event.pivots == (60, 100)
        assert event.level == pytest.approx(99.5)
        expired = detect_patterns(series, event.confirm_idx + 10, params)
        assert expired is not None and expired["double_top_confirmed"] is None

    def test_pullback_hold_on_valid_line(self) -> None:
        """有效上升趋势线上回踩后收复为 1。"""
        series = _trend_series(130, {30: 1.0, 60: 1.0, 90: 1.0, 120: 1.0})
        events = detect_patterns(series, 129, PatternParams(window=120))
        assert events is not None and events["pullback_hold"] is not None


# ── 趋势环境与整数关口 ────────────────────────────────────────────────


class TestRegime:
    def test_straight_trend_and_flat_range(self) -> None:
        """严格对数直线：趋势强度 1、横盘强度 0；完全水平：0 与 1。"""
        trend = [100 * math.exp(0.01 * i) for i in range(80)]
        out = trend_regime(trend, 79, 60, 1)
        assert out is not None
        assert out["trend_strength"] == pytest.approx(1.0)
        assert out["range_strength"] == pytest.approx(0.0, abs=1e-9)
        flat = trend_regime([100.0] * 80, 79, 60, 1)
        assert flat == {"trend_strength": 0.0, "range_strength": 1.0}

    def test_smoothing_needs_warmup(self) -> None:
        """EMA 平滑需要额外预热，不足时不出值。"""
        closes = [100 + i for i in range(70)]
        assert trend_regime(closes, 69, 60, 5) is None
        assert trend_regime(closes, 69, 60, 1) is not None

    @pytest.mark.parametrize(
        ("close", "expected"),
        [(3049.0, (3049 / 3000 - 1) * 100), (3051.0, (3051 / 3100 - 1) * 100), (40.0, None)],
    )
    def test_round_number(self, close: float, expected: float | None) -> None:
        """取最近关口的有符号距离；最近关口为 0 时无值。"""
        value = round_number_distance_pct(close, 100.0)
        if expected is None:
            assert value is None
        else:
            assert value == pytest.approx(expected)


# ── 无前视：前缀不变性 ────────────────────────────────────────────────


class TestPrefixInvariance:
    def test_all_structures_ignore_future_bars(self) -> None:
        """对每个目标日，用截断到 t 的数据与全量数据计算的结构逐位一致。"""
        series = _random_series(520, seed=7)
        overlay_params = OverlayParams(trend_window=120, level_window=250)
        pattern_params = PatternParams()
        for t in range(250, 520, 9):
            short = _prefix(series, t)
            for direction in ("up", "down"):
                params = TrendlineParams(direction=direction)
                assert fit_trendline(series, t, params) == fit_trendline(short, t, params)
            assert compute_levels(series, t, LevelParams()) == compute_levels(
                short, t, LevelParams()
            )
            assert detect_patterns(series, t, pattern_params) == detect_patterns(
                short, t, pattern_params
            )
            assert trend_regime(series.closes, t, 60, 3) == trend_regime(short.closes, t, 60, 3)
            assert build_overlay(series, t, overlay_params) == build_overlay(
                short, t, overlay_params
            )

    def test_fixed_window_ignores_older_history(self) -> None:
        """只依赖固定尾部窗口：截掉窗口之前的历史不改变结果（实时与回测一致）。"""
        series = _random_series(600, seed=11)
        t = 599
        params = TrendlineParams(window=150)
        start = t - 150 + 1
        tail = PriceSeries(series.highs[start:], series.lows[start:], series.closes[start:])
        full = fit_trendline(series, t, params)
        cut = fit_trendline(tail, t - start, params)
        assert (full is None) == (cut is None)
        if full is not None and cut is not None:
            assert trendline_outputs(series, full) == trendline_outputs(tail, cut)
        level_full = compute_levels(series, t, LevelParams(window=150))
        level_cut = compute_levels(tail, t - start, LevelParams(window=150))
        assert level_full is not None and level_cut is not None
        assert level_outputs(series, level_full) == level_outputs(tail, level_cut)


# ── 因子模板 ────────────────────────────────────────────────────────


def _ctx(
    series: PriceSeries, *, drop_high_on: int | None = None
) -> tuple[FactorContext, list[date]]:
    """把价格序列装进 FactorContext。"""
    start = date(2020, 1, 1)
    bars: dict[tuple[str, date], Any] = {}
    dates: list[date] = []
    for i in range(len(series)):
        d = start + timedelta(days=i)
        dates.append(d)
        bars[("000300", d)] = SimpleNamespace(
            high_price=None if i == drop_high_on else series.highs[i],
            low_price=series.lows[i],
            close_price=series.closes[i],
        )
    return FactorContext(index_bars=bars), dates


class TestStructureFactors:
    def test_trendline_factor_matches_domain(self) -> None:
        """trendline 模板输出与领域函数一致。"""
        series = _trend_series(130, {30: 1.0, 60: 1.0, 90: 1.0})
        ctx, dates = _ctx(series)
        registry = get_factor_template_registry()
        instance = registry.resolve_params("trendline", {"output": "touch_count"})
        value = instance.computer.compute("000300", dates[129], ctx)
        assert value.numeric == 3.0

    def test_missing_high_low_returns_none(self) -> None:
        """当日缺最高价：不出值并给出原因，不用收盘价顶替。"""
        series = _trend_series(130, {30: 1.0, 60: 1.0, 90: 1.0})
        ctx, dates = _ctx(series, drop_high_on=129)
        instance = get_factor_template_registry().resolve_params("price_level", {"window": 100})
        value = instance.computer.compute("000300", dates[129], ctx)
        assert value.numeric is None
        assert "缺失" in value.payload["reason"]

    def test_outputs_share_state_within_context(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """同一上下文中不同 output 的实例只计算一次几何状态。"""
        series = _random_series(300, seed=3)
        ctx, dates = _ctx(series)
        calls: list[int] = []
        original = technical_structure.fit_trendline

        def _counting(s: PriceSeries, t: int, p: TrendlineParams) -> Any:
            calls.append(t)
            return original(s, t, p)

        monkeypatch.setattr(technical_structure, "fit_trendline", _counting)
        registry = get_factor_template_registry()
        targets = dates[200:210]
        for output in ("distance_pct", "touch_count", "valid"):
            instance = registry.resolve_params("trendline", {"output": output})
            instance.computer.compute_batch("000300", targets, ctx)
        assert len(calls) == len(targets)

    @pytest.mark.parametrize(
        ("template_id", "params"),
        [
            ("trendline", {"direction": "down", "output": "slope_pct_per_day"}),
            ("price_level", {"output": "role_state"}),
            ("pattern_event", {"output": "double_bottom_confirmed"}),
            ("trend_regime", {"smooth_period": 3, "output": "range_strength"}),
            ("round_number_distance", {"step": 50.0}),
            ("td_sequential", {"output": "countdown"}),
            ("td_sequential", {"window": 200, "output": "tdst_support_distance_pct"}),
        ],
    )
    def test_short_context_matches_long_context(
        self, template_id: str, params: dict[str, Any]
    ) -> None:
        """只装载回望窗口的短上下文与全历史上下文结果一致。"""
        series = _random_series(700, seed=5)
        long_ctx, dates = _ctx(series)
        keep = 420
        tail = PriceSeries(series.highs[-keep:], series.lows[-keep:], series.closes[-keep:])
        short_ctx, short_dates = _ctx(tail)
        offset = len(series) - keep
        instance = get_factor_template_registry().resolve_params(template_id, params)
        for back in (0, 3, 8):
            long_value = instance.computer.compute("000300", dates[-1 - back], long_ctx)
            short_value = instance.computer.compute(
                "000300", short_dates[len(series) - 1 - back - offset], short_ctx
            )
            assert long_value.numeric == short_value.numeric

    def test_invalid_window_span_combination_rejected(self) -> None:
        """窗口容纳不下两个摆动点的参数组合在构造期拒绝。"""
        registry = get_factor_template_registry()
        with pytest.raises(ValueError):
            registry.resolve_params("trendline", {"window": 40, "swing_span": 20}).computer
