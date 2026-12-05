"""跳空缺口算法（domain/technical/gaps）与 price_gap 因子模板的回归测试。"""

from __future__ import annotations

import math
import random
from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from quant_etf_api.domain.technical.gaps import GapParams, detect_gaps, gap_outputs
from quant_etf_api.domain.technical.series import PriceSeries
from quant_etf_api.factors.base import FactorContext
from quant_etf_api.factors.catalog import (
    OHLC_DEPENDENT_TEMPLATE_IDS,
    get_factor_template_registry,
)

# ── 合成序列 ────────────────────────────────────────────────────────


def _bars(closes: list[float], width: float = 0.005) -> PriceSeries:
    """按收盘价构造高低价为收盘价 ±width 的序列。"""
    return PriceSeries([c * (1 + width) for c in closes], [c * (1 - width) for c in closes], closes)


def _flat(n: int, level: float = 100.0) -> list[float]:
    """长度为 n 的水平收盘价。"""
    return [level] * n


def _params(**overrides: Any) -> GapParams:
    """以小窗口为默认值的参数。"""
    base: dict[str, Any] = {"window": 40, "breakout_window": 10, "event_window": 5}
    base.update(overrides)
    return GapParams(**base)


def _outputs(
    series: PriceSeries, t: int, params: GapParams, opens: list[float | None] | None = None
):
    """计算 t 日全部分量。"""
    opens = opens if opens is not None else [None] * len(series)
    gaps = detect_gaps(series, params.min_gap_pct)
    return gap_outputs(series, opens, gaps, t, params)


# ── 缺口识别与回补 ──────────────────────────────────────────────────


class TestDetectGaps:
    def test_up_and_down_gap_with_fill(self) -> None:
        """严格向上 / 向下缺口识别，回补日为价格回到缺口起点的首日。"""
        closes = _flat(5) + [110.0, 111.0, 112.0, 100.0, 90.0, 89.0, 100.0]
        series = _bars(closes)
        gaps = detect_gaps(series, 0.0)
        up = gaps[0]
        assert (up.index, up.direction) == (5, 1)
        assert up.size_pct == pytest.approx((110 * 0.995 / (100 * 1.005) - 1) * 100)
        assert up.fill_index == 8  # 第 8 根最低价 99.5 回到 100.5 以下
        down = next(g for g in gaps if g.direction < 0 and g.index == 9)
        assert down.fill_index == 11

    def test_min_gap_pct_filters_small_gaps(self) -> None:
        """幅度不超过下限的跳空不计入。"""
        series = _bars(_flat(5) + [101.5] * 3)  # 缺口约 0.5%
        assert len(detect_gaps(series, 0.0)) == 1
        assert detect_gaps(series, 1.0) == []

    def test_overlapping_bars_are_not_gaps(self) -> None:
        """高低价区间有重叠时不是缺口（只是高开）。"""
        series = _bars(_flat(5) + [100.8] * 3)
        assert detect_gaps(series, 0.0) == []


# ── 目标日分量 ──────────────────────────────────────────────────────


class TestGapOutputs:
    def test_insufficient_window_returns_none(self) -> None:
        """数据不足窗口时不出值。"""
        assert _outputs(_bars(_flat(30)), 29, _params()) is None

    def test_gap_pct_and_overnight(self) -> None:
        """当日缺口幅度与隔夜跳空。"""
        closes = _flat(45) + [110.0]
        series = _bars(closes)
        opens: list[float | None] = [None] * 45 + [109.0]
        out = _outputs(series, 45, _params(), opens)
        assert out is not None
        assert out["gap_pct"] == pytest.approx((110 * 0.995 / 100.5 - 1) * 100)
        assert out["overnight_pct"] == pytest.approx(9.0)
        prev = _outputs(series, 44, _params(), opens)
        assert prev is not None and prev["gap_pct"] == 0.0 and prev["overnight_pct"] is None

    def test_breakaway_requires_new_high_and_expires(self) -> None:
        """越过前高的未回补缺口为突破缺口，保持 event_window 日后归 0。"""
        series = _bars(_flat(45) + [110.0] * 10)
        p = _params(event_window=3)
        assert _outputs(series, 45, p)["breakaway"] == 1.0
        assert _outputs(series, 47, p)["breakaway"] == 1.0
        assert _outputs(series, 48, p)["breakaway"] == 0.0

    def test_gap_inside_range_is_not_breakaway(self) -> None:
        """缺口当日收盘未越过前 N 日最高价时不是突破缺口。"""
        closes = _flat(40) + [120.0] + _flat(4) + [110.0]
        out = _outputs(_bars(closes), 45, _params())
        assert out["gap_pct"] > 0
        assert out["breakaway"] == 0.0

    def test_unfilled_run_counts_consecutive_same_direction(self) -> None:
        """连续三个未回补向上缺口计为 +3；最新缺口回补后归 0。"""
        closes = _flat(41) + [105.0, 105.0, 110.0, 110.0, 116.0, 116.0]
        series = _bars(closes)
        assert _outputs(series, 46, _params())["unfilled_run"] == 3.0
        partial = _bars(closes + [115.0])  # 最低价 114.43 未回到 110.55，且与前一根重叠
        assert _outputs(partial, 47, _params())["unfilled_run"] == 3.0
        # 宽幅 K 线：最低价 110 ≤ 110.55 回补最新缺口，最高价 116 与前一根重叠不形成新缺口
        back = PriceSeries(series.highs + [116.0], series.lows + [110.0], series.closes + [112.0])
        assert _outputs(back, 47, _params())["unfilled_run"] == 0.0

    def test_support_and_resistance_distance(self) -> None:
        """未回补缺口的剩余区间上 / 下沿距离；部分回补收窄区间。"""
        closes = _flat(45) + [110.0, 109.0]
        series = _bars(closes)
        out = _outputs(series, 46, _params())
        top = 109.0 * 0.995  # 部分回补后剩余区间上沿为缺口以来的最低价
        assert out["support_gap_distance_pct"] == pytest.approx((109.0 / top - 1) * 100)
        assert out["resistance_gap_distance_pct"] is None
        down = _bars(_flat(45) + [90.0])
        out_down = _outputs(down, 45, _params())
        assert out_down["resistance_gap_distance_pct"] == pytest.approx((90 * 1.005 / 90 - 1) * 100)

    def test_quick_fill(self) -> None:
        """缺口在 fill_window 日内回补记为快速回补，超过则不算。"""
        closes = _flat(45) + [110.0, 110.0, 100.0]
        series = _bars(closes)
        assert _outputs(series, 47, _params(fill_window=2))["quick_fill"] == 1.0
        assert _outputs(series, 47, _params(fill_window=1))["quick_fill"] == 0.0
        late = _bars(closes + _flat(6))
        assert _outputs(late, 53, _params(fill_window=2, event_window=5))["quick_fill"] == 0.0

    def test_island_top_and_bottom(self) -> None:
        """向上缺口后接向下缺口为顶部岛形（−1），镜像为底部岛形（+1）。"""
        top = _bars(_flat(45) + [110.0, 111.0, 110.0, 100.0])
        assert _outputs(top, 48, _params())["island_reversal"] == -1.0
        assert _outputs(top, 47, _params())["island_reversal"] == 0.0
        bottom = _bars(_flat(45) + [90.0, 89.0, 100.0])
        assert _outputs(bottom, 47, _params())["island_reversal"] == 1.0
        too_long = _bars(_flat(45) + [110.0] * 5 + [100.0])
        assert _outputs(too_long, 50, _params(island_max_bars=3))["island_reversal"] == 0.0

    def test_window_excludes_old_gaps(self) -> None:
        """窗口之外形成的缺口不计入（缺口前一根须在窗口内）。"""
        series = _bars(_flat(10) + [110.0] * 40)
        out = _outputs(series, 49, _params(window=39))
        assert out["unfilled_run"] == 0.0 and out["support_gap_distance_pct"] is None
        out_in = _outputs(series, 49, _params(window=41))
        assert out_in["unfilled_run"] == 1.0

    def test_prefix_consistency(self) -> None:
        """在截断到 t 的序列上计算与在长序列上计算逐位一致（无前视）。"""
        rng = random.Random(7)
        closes = [3000.0]
        for _ in range(299):
            closes.append(closes[-1] * math.exp(rng.gauss(0, 0.015)))
        series = _bars(closes, width=0.003)
        p = _params(window=60, breakout_window=20)
        for t in range(60, 300, 17):
            prefix = PriceSeries(series.highs[: t + 1], series.lows[: t + 1], closes[: t + 1])
            assert _outputs(prefix, t, p) == _outputs(series, t, p)

    @pytest.mark.parametrize(
        "overrides",
        [{"window": 1}, {"min_gap_pct": -0.1}, {"fill_window": 0}, {"breakout_window": 40}],
    )
    def test_invalid_params(self, overrides: dict[str, Any]) -> None:
        """参数越界报错。"""
        with pytest.raises(ValueError):
            _params(**overrides)


# ── 因子模板 ────────────────────────────────────────────────────────


def _ctx(series: PriceSeries, opens: list[float | None]) -> tuple[FactorContext, list[date]]:
    """把序列装进 FactorContext。"""
    start = date(2020, 1, 1)
    bars: dict[tuple[str, date], Any] = {}
    dates: list[date] = []
    for i in range(len(series)):
        d = start + timedelta(days=i)
        dates.append(d)
        bars[("000300", d)] = SimpleNamespace(
            open_price=opens[i],
            high_price=series.highs[i],
            low_price=series.lows[i],
            close_price=series.closes[i],
        )
    return FactorContext(index_bars=bars), dates


class TestPriceGapFactor:
    def test_registered_and_ohlc_dependent(self) -> None:
        """模板已注册，且在依赖高低价的模板集合中。"""
        assert get_factor_template_registry().get("price_gap") is not None
        assert "price_gap" in OHLC_DEPENDENT_TEMPLATE_IDS

    def test_factor_matches_domain(self) -> None:
        """模板输出与领域函数一致，参数写入 payload。"""
        closes = _flat(125) + [110.0, 111.0]
        series = _bars(closes)
        opens: list[float | None] = [c for c in closes]
        ctx, dates = _ctx(series, opens)
        registry = get_factor_template_registry()
        for output, expected in (("breakaway", 1.0), ("unfilled_run", 1.0)):
            instance = registry.resolve_params("price_gap", {"output": output})
            value = instance.computer.compute("000300", dates[126], ctx)
            assert value.numeric == expected
            assert value.payload["output"] == output

    def test_missing_open_only_blanks_overnight(self) -> None:
        """开盘价缺失只让 overnight_pct 不出值，其他分量照常。"""
        series = _bars(_flat(125) + [110.0])
        ctx, dates = _ctx(series, [None] * 126)
        registry = get_factor_template_registry()
        overnight = registry.resolve_params("price_gap", {"output": "overnight_pct"})
        gap = registry.resolve_params("price_gap", {"output": "gap_pct"})
        assert overnight.computer.compute("000300", dates[125], ctx).numeric is None
        assert gap.computer.compute("000300", dates[125], ctx).numeric > 0

    def test_insufficient_history_reports_reason(self) -> None:
        """历史不足窗口时不出值并给出原因。"""
        series = _bars(_flat(50))
        ctx, dates = _ctx(series, [None] * 50)
        instance = get_factor_template_registry().resolve_params("price_gap", {})
        value = instance.computer.compute("000300", dates[49], ctx)
        assert value.numeric is None
        assert "不足" in value.payload["reason"]
