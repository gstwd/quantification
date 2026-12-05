"""内置因子计算器单元测试。

- 构造 mock FactorContext（含模拟的 index_bars dict）
- 测试每个 FactorComputer 的核心计算逻辑
- 覆盖：正常值、数据不足返回 None、公式验证、单调性
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta

import pytest

from quant_etf_api.factors.base import FactorContext
from quant_etf_api.factors.builtins.breadth import BreadthMAComputer
from quant_etf_api.factors.builtins.macro import PMIMomentumComputer
from quant_etf_api.factors.builtins.momentum import (
    DaysDownUpComputer,
    LowAmplitudeMomentumComputer,
    PricePositionIrComputer,
    ReturnComputer,
    RsrsComputer,
    SharpeComputer,
    _calc_nd_return,
)
from quant_etf_api.factors.builtins.oscillators import KDJComputer, MACDComputer
from quant_etf_api.factors.builtins.technical import (
    ATRComputer,
    DaysBeyondUpperLowerComputer,
    DonchianHighComputer,
    DonchianLowComputer,
    DrawdownComputer,
    MADeviationComputer,
)
from quant_etf_api.factors.builtins.volatility import (
    HighLowRangeComputer,
    ReturnStdComputer,
    VolatilityComputer,
)
from quant_etf_api.factors.builtins.volume import AmountRatioComputer, VolumeRatioComputer
from quant_etf_api.factors.catalog import FactorTemplateRegistry, build_default_registry


# ─── 测试辅助：轻量 mock 数据行 ─────────────────────────────────────────────────


@dataclass
class MockBar:
    """模拟 IndexDailyBarModel 行，仅保留计算所需字段。"""

    volume: float | None = None
    close_price: float | None = None
    open_price: float | None = None
    high_price: float | None = None
    low_price: float | None = None
    change_pct: float | None = None
    turnover: float | None = None


def _build_index_bars(
    index_code: str,
    trade_date: date,
    n_days: int,
    base_volume: float = 1000.0,
    base_close: float = 100.0,
    daily_return: float = 0.001,
) -> dict:
    """构造指定指数的 n_days 天历史 K 线数据（含 trade_date 当日）。

    从 trade_date 向前推 n_days-1 天，收盘价按 daily_return 递增。

    Args:
        index_code: 指数代码。
        trade_date: 最新交易日。
        n_days: 生成的历史天数（含 trade_date 当日）。
        base_volume: 最早一日的成交量。
        base_close: 最早一日的收盘价。
        daily_return: 每日收益率，用于模拟价格序列。

    Returns:
        符合 FactorContext.index_bars 格式的 dict。
    """
    bars = {}
    close = base_close
    for i in range(n_days - 1, -1, -1):
        dt = trade_date - timedelta(days=i)
        bars[(index_code, dt)] = MockBar(
            volume=base_volume * (1 + (n_days - 1 - i) * 0.01),
            close_price=round(close, 6),
            change_pct=round(daily_return * 100, 4),
        )
        close = close * (1 + daily_return)
    return bars


def _build_ohlc_bars(
    index_code: str,
    trade_date: date,
    n_days: int,
) -> dict:
    """构造带真实波动的完整 OHLC 历史 K 线（供日内位置/区间/RSRS 类因子使用）。

    收盘价按正弦叠加线性趋势生成，保证收益率可变，避免常数序列
    触发"标准差为 0"等退化分支。

    Args:
        index_code: 指数代码。
        trade_date: 最新交易日。
        n_days: 生成的历史天数（含 trade_date 当日）。

    Returns:
        符合 FactorContext.index_bars 格式的 dict。
    """
    bars = {}
    for i in range(n_days - 1, -1, -1):
        dt = trade_date - timedelta(days=i)
        k = n_days - 1 - i
        close = 100.0 + 10.0 * math.sin(k / 23.0) + k * 0.02
        bars[(index_code, dt)] = MockBar(
            volume=1000.0,
            close_price=round(close, 6),
            open_price=close - 0.3 * math.sin(k / 5.0),
            high_price=close + 1.0 + math.cos(k / 7.0),
            low_price=close - 1.0 - math.cos(k / 11.0),
        )
    return bars


class TestOhlcTechnicalComputers:
    """ATR 与 Donchian 因子的 OHLC 缺失处理测试。"""

    @pytest.mark.parametrize(
        "computer",
        [
            ATRComputer(period=14),
            DonchianHighComputer(period=20),
            DonchianLowComputer(period=20),
        ],
    )
    def test_returns_none_when_high_and_low_are_missing(
        self,
        computer: ATRComputer | DonchianHighComputer | DonchianLowComputer,
    ) -> None:
        """高低价缺失时应返回空因子值而非抛出计算异常。

        Args:
            computer: 需要完整高低价的技术因子计算器。
        """
        trade_date = date(2024, 6, 1)
        bars = _build_index_bars("H30217", trade_date, n_days=25)
        for bar in bars.values():
            bar.high_price = None
            bar.low_price = None

        result = computer.compute("H30217", trade_date, FactorContext(index_bars=bars))

        assert result.numeric is None
        assert result.payload is not None
        assert "日线数据不足" in result.payload["reason"]


class TestOscillatorComputers:
    """MACD 与 KDJ 的批量计算和缺失数据处理。"""

    @pytest.mark.parametrize("output", ["dif", "dea", "hist"])
    def test_macd_outputs_numeric(self, output: str) -> None:
        """三种 MACD 输出在历史充足时均应有数值。"""
        trade_date = date(2024, 6, 1)
        bars = _build_ohlc_bars("000300", trade_date, n_days=160)
        result = MACDComputer(output=output).compute(
            "000300", trade_date, FactorContext(index_bars=bars)
        )
        assert result.numeric is not None
        assert result.payload["output"] == output

    @pytest.mark.parametrize("output", ["k", "d", "j"])
    def test_kdj_outputs_numeric(self, output: str) -> None:
        """三种 KDJ 输出在 OHLC 充足时均应有数值。"""
        trade_date = date(2024, 6, 1)
        bars = _build_ohlc_bars("000300", trade_date, n_days=60)
        result = KDJComputer(output=output).compute(
            "000300", trade_date, FactorContext(index_bars=bars)
        )
        assert result.numeric is not None
        assert result.payload["output"] == output

    def test_kdj_requires_high_low(self) -> None:
        """高低价缺失时 KDJ 不伪造结果。"""
        trade_date = date(2024, 6, 1)
        bars = _build_index_bars("000300", trade_date, n_days=60)
        result = KDJComputer().compute(
            "000300", trade_date, FactorContext(index_bars=bars)
        )
        assert result.numeric is None


# ─── VolumeRatioComputer ─────────────────────────────────────────────────────────


class TestVolumeRatioComputer:
    _computer = VolumeRatioComputer()

    def test_spec_factor_id(self) -> None:
        assert self._computer.spec.factor_id == "volume_ratio_20d"

    def test_spec_category(self) -> None:
        assert self._computer.spec.category == "volume"

    def test_normal_compute(self) -> None:
        """正常场景：有足够历史数据，量比应为正数。"""
        trade_date = date(2024, 6, 1)
        bars = _build_index_bars("510300", trade_date, n_days=25)
        ctx = FactorContext(index_bars=bars)
        result = self._computer.compute("510300", trade_date, ctx)
        assert result.numeric is not None
        assert result.numeric > 0

    def test_no_data_returns_default(self) -> None:
        """无任何数据时应返回 None（区分无数据与量比恰好为 1）。"""
        ctx = FactorContext()
        result = self._computer.compute("510300", date(2024, 6, 1), ctx)
        assert result.numeric is None

    def test_missing_today_bar(self) -> None:
        """当日无 K 线时返回 None。"""
        trade_date = date(2024, 6, 1)
        # 只有前一天的数据，没有当日
        bars = _build_index_bars("510300", trade_date - timedelta(days=1), n_days=20)
        ctx = FactorContext(index_bars=bars)
        result = self._computer.compute("510300", trade_date, ctx)
        assert result.numeric is None

    def test_payload_contains_period(self) -> None:
        """payload 中应包含 period 字段。"""
        trade_date = date(2024, 6, 1)
        bars = _build_index_bars("510300", trade_date, n_days=25)
        ctx = FactorContext(index_bars=bars)
        result = self._computer.compute("510300", trade_date, ctx)
        assert result.payload.get("period") == 20

    def test_period_changes_average_window(self) -> None:
        """不同周期取不同的分母窗口，短窗口与长窗口结果应不同。"""
        trade_date = date(2024, 6, 1)
        bars = _build_index_bars("510300", trade_date, n_days=25)
        ctx = FactorContext(index_bars=bars)
        short = VolumeRatioComputer(period=5).compute("510300", trade_date, ctx)
        long = VolumeRatioComputer(period=20).compute("510300", trade_date, ctx)
        assert short.numeric is not None and long.numeric is not None
        assert short.numeric != long.numeric

    def test_matches_ratio_formula(self) -> None:
        """默认 20 日口径等于 当日成交量 / 近 20 个交易日平均成交量。"""
        trade_date = date(2024, 6, 1)
        bars = {}
        for i in range(25, 0, -1):
            bars[("510300", trade_date - timedelta(days=i))] = MockBar(
                close_price=100.0, volume=float(1000 + i)
            )
        bars[("510300", trade_date)] = MockBar(close_price=100.0, volume=5000.0)
        ctx = FactorContext(index_bars=bars)
        result = VolumeRatioComputer(period=20).compute("510300", trade_date, ctx)
        previous = [float(1000 + i) for i in range(20, 0, -1)]
        expected = round(5000.0 / (sum(previous) / len(previous)), 4)
        assert result.numeric == expected


# ─── _calc_nd_return 通用函数 ─────────────────────────────────────────────────────


class TestCalcNdReturn:
    def test_returns_none_when_no_today_bar(self) -> None:
        ctx = FactorContext()
        assert _calc_nd_return("510300", date(2024, 6, 1), ctx, n=5) is None

    def test_returns_none_when_insufficient_history(self) -> None:
        trade_date = date(2024, 6, 1)
        bars = _build_index_bars("510300", trade_date, n_days=4)  # 只有3条历史
        ctx = FactorContext(index_bars=bars)
        assert _calc_nd_return("510300", trade_date, ctx, n=5) is None

    def test_positive_return_on_rising_prices(self) -> None:
        """价格单调上涨时，收益率应为正。"""
        trade_date = date(2024, 6, 1)
        bars = _build_index_bars("510300", trade_date, n_days=10, daily_return=0.01)
        ctx = FactorContext(index_bars=bars)
        result = _calc_nd_return("510300", trade_date, ctx, n=5)
        assert result is not None
        assert result > 0

    def test_negative_return_on_falling_prices(self) -> None:
        """价格单调下跌时，收益率应为负。"""
        trade_date = date(2024, 6, 1)
        bars = _build_index_bars("510300", trade_date, n_days=10, daily_return=-0.01)
        ctx = FactorContext(index_bars=bars)
        result = _calc_nd_return("510300", trade_date, ctx, n=5)
        assert result is not None
        assert result < 0


# ─── ReturnComputer(period=5) ─────────────────────────────────────────────────────────────


class TestReturnComputer5d:
    _computer = ReturnComputer(period=5)

    def test_spec(self) -> None:
        assert self._computer.spec.factor_id == "return_5d"
        assert self._computer.spec.category == "momentum"

    def test_positive_return(self) -> None:
        """价格单调上涨时，5日收益率应为正值。"""
        trade_date = date(2024, 6, 1)
        bars = _build_index_bars("510300", trade_date, n_days=10, daily_return=0.01)
        ctx = FactorContext(index_bars=bars)
        result = self._computer.compute("510300", trade_date, ctx)
        assert result.numeric is not None
        assert result.numeric > 4.0  # 每日 1%，5日约 5%

    def test_none_when_insufficient_data(self) -> None:
        """历史数据不足5条时应返回 None。"""
        trade_date = date(2024, 6, 1)
        bars = _build_index_bars("510300", trade_date, n_days=3)  # 只有2条历史
        ctx = FactorContext(index_bars=bars)
        result = self._computer.compute("510300", trade_date, ctx)
        assert result.numeric is None


# ─── ReturnComputer(period=20) ────────────────────────────────────────────────────────────


class TestReturnComputer20d:
    _computer = ReturnComputer(period=20)

    def test_spec(self) -> None:
        assert self._computer.spec.factor_id == "return_20d"

    def test_requires_20_history_bars(self) -> None:
        """少于20条历史数据时应返回 None。"""
        trade_date = date(2024, 6, 1)
        bars = _build_index_bars("510300", trade_date, n_days=15)
        ctx = FactorContext(index_bars=bars)
        result = self._computer.compute("510300", trade_date, ctx)
        assert result.numeric is None

    def test_returns_value_with_sufficient_data(self) -> None:
        """满足21条数据时应返回非 None 值。"""
        trade_date = date(2024, 6, 1)
        bars = _build_index_bars("510300", trade_date, n_days=25, daily_return=0.002)
        ctx = FactorContext(index_bars=bars)
        result = self._computer.compute("510300", trade_date, ctx)
        assert result.numeric is not None
        assert result.numeric > 0

    def test_monotone_property(self) -> None:
        """n=5 的收益率应小于 n=20 的收益率（同等每日涨幅下，时间窗口越长收益越大）。"""
        trade_date = date(2024, 6, 1)
        bars = _build_index_bars("510300", trade_date, n_days=25, daily_return=0.01)
        ctx = FactorContext(index_bars=bars)
        r5 = ReturnComputer(period=5).compute("510300", trade_date, ctx).numeric
        r20 = ReturnComputer(period=20).compute("510300", trade_date, ctx).numeric
        assert r5 is not None and r20 is not None
        assert r20 > r5


# ─── ReturnComputer(period=60) ────────────────────────────────────────────────────────────


class TestReturnComputer60d:
    _computer = ReturnComputer(period=60)

    def test_spec(self) -> None:
        assert self._computer.spec.factor_id == "return_60d"

    def test_requires_60_history_bars(self) -> None:
        """少于60条历史数据时应返回 None。"""
        trade_date = date(2024, 6, 1)
        bars = _build_index_bars("510300", trade_date, n_days=30)
        ctx = FactorContext(index_bars=bars)
        result = self._computer.compute("510300", trade_date, ctx)
        assert result.numeric is None

    def test_returns_value_with_sufficient_data(self) -> None:
        """满足61条数据时应返回非 None 值。"""
        trade_date = date(2024, 6, 1)
        bars = _build_index_bars("510300", trade_date, n_days=65, daily_return=0.002)
        ctx = FactorContext(index_bars=bars)
        result = self._computer.compute("510300", trade_date, ctx)
        assert result.numeric is not None
        assert result.numeric > 0


# ─── Volatility20dComputer ────────────────────────────────────────────────────────


class TestVolatilityComputer:
    _computer = VolatilityComputer()

    def test_spec(self) -> None:
        assert self._computer.spec.factor_id == "volatility_20d"
        assert self._computer.spec.category == "volatility"

    def test_insufficient_data(self) -> None:
        """少于21个收盘价时应返回 None。"""
        trade_date = date(2024, 6, 1)
        bars = _build_index_bars("510300", trade_date, n_days=10)
        ctx = FactorContext(index_bars=bars)
        result = self._computer.compute("510300", trade_date, ctx)
        assert result.numeric is None
        assert result.payload.get("required") == 21

    def test_zero_return_sequence(self) -> None:
        """收益率全为 0 时（价格不变），波动率应为 0。"""
        trade_date = date(2024, 6, 1)
        bars = {
            ("510300", trade_date - timedelta(days=i)): MockBar(close_price=100.0)
            for i in range(25)
        }
        ctx = FactorContext(index_bars=bars)
        result = self._computer.compute("510300", trade_date, ctx)
        assert result.numeric == 0.0

    def test_high_vol_greater_than_low_vol(self) -> None:
        """高波动序列（大幅交替涨跌）的年化波动率应大于低波动序列（小幅交替涨跌）。"""
        trade_date = date(2024, 6, 1)

        # 低波动：交替 +0.1%/-0.1%，25条
        closes_low = [100.0]
        for i in range(24):
            closes_low.append(closes_low[-1] * (1.001 if i % 2 == 0 else 0.999))
        bars_low = {
            ("510300", trade_date - timedelta(days=24 - i)): MockBar(close_price=closes_low[i])
            for i in range(25)
        }
        ctx_low = FactorContext(index_bars=bars_low)
        result_low = self._computer.compute("510300", trade_date, ctx_low)

        # 高波动：交替 +3%/-3%，25条
        closes_high = [100.0]
        for i in range(24):
            closes_high.append(closes_high[-1] * (1.03 if i % 2 == 0 else 0.97))
        bars_high = {
            ("510300", trade_date - timedelta(days=24 - i)): MockBar(close_price=closes_high[i])
            for i in range(25)
        }
        ctx_high = FactorContext(index_bars=bars_high)
        result_high = self._computer.compute("510300", trade_date, ctx_high)

        assert result_low.numeric is not None
        assert result_high.numeric is not None
        assert result_high.numeric > result_low.numeric

    def test_formula_verification(self) -> None:
        """手动验证公式：std(ddof=1) × sqrt(252) × 100。"""
        trade_date = date(2024, 6, 1)
        # 构造已知收益率：交替 +1%/-1%，21个收盘价
        closes = [100.0]
        for i in range(20):
            closes.append(closes[-1] * (1.01 if i % 2 == 0 else 0.99))
        bars = {
            ("510300", trade_date - timedelta(days=20 - i)): MockBar(close_price=closes[i])
            for i in range(21)
        }
        ctx = FactorContext(index_bars=bars)
        result = self._computer.compute("510300", trade_date, ctx)

        # 手动计算期望值
        returns = [(closes[i] - closes[i - 1]) / closes[i - 1] for i in range(1, 21)]
        mean = sum(returns) / len(returns)
        std = math.sqrt(sum((r - mean) ** 2 for r in returns) / (len(returns) - 1))
        expected = round(std * math.sqrt(252) * 100, 4)

        assert result.numeric == pytest.approx(expected, rel=1e-4)

    def test_result_is_positive(self) -> None:
        """有真实波动的价格序列，年化波动率应为正数。"""
        trade_date = date(2024, 6, 1)
        # 使用交替涨跌产生非零方差
        closes = [100.0]
        for i in range(24):
            closes.append(closes[-1] * (1.01 if i % 2 == 0 else 0.99))
        bars = {
            ("510300", trade_date - timedelta(days=24 - i)): MockBar(close_price=closes[i])
            for i in range(25)
        }
        ctx = FactorContext(index_bars=bars)
        result = self._computer.compute("510300", trade_date, ctx)
        assert result.numeric is not None
        assert result.numeric > 0

    def test_payload_contains_sample_count(self) -> None:
        """payload 中应包含 sample_count 字段。"""
        trade_date = date(2024, 6, 1)
        bars = _build_index_bars("510300", trade_date, n_days=25)
        ctx = FactorContext(index_bars=bars)
        result = self._computer.compute("510300", trade_date, ctx)
        assert "sample_count" in result.payload

    def test_period_selects_window(self) -> None:
        """周期参数决定纳入多少日收益率：17 日与 20 日窗口结果不同。"""
        trade_date = date(2024, 6, 1)
        closes = [100.0]
        for i in range(24):
            closes.append(closes[-1] * (1.02 if i % 3 else 0.985))
        bars = {
            ("510300", trade_date - timedelta(days=24 - i)): MockBar(close_price=closes[i])
            for i in range(25)
        }
        ctx = FactorContext(index_bars=bars)
        short = VolatilityComputer(period=17).compute("510300", trade_date, ctx)
        long = VolatilityComputer(period=20).compute("510300", trade_date, ctx)
        assert short.numeric is not None and long.numeric is not None
        assert short.numeric != long.numeric

    def test_compute_batch_matches_compute(self) -> None:
        """批量与逐点计算结果必须一致。"""
        trade_date = date(2024, 6, 1)
        bars = _build_index_bars("510300", trade_date, n_days=30)
        ctx = FactorContext(index_bars=bars)
        dates = [trade_date - timedelta(days=i) for i in range(5)]
        batch = self._computer.compute_batch("510300", dates, ctx)
        for day in dates:
            point = self._computer.compute("510300", day, ctx)
            assert batch[day].numeric == point.numeric

    def test_rejects_period_below_two(self) -> None:
        """周期小于 2 无法构成日收益率样本，构造即报错。"""
        with pytest.raises(ValueError):
            VolatilityComputer(period=1)


# ─── FactorTemplateRegistry ──────────────────────────────────────────────────────


class TestFactorTemplateRegistry:
    def test_default_registry_has_all_templates(self) -> None:
        """默认注册表应包含全部内置模板。"""
        registry = build_default_registry()
        assert len(registry.all()) == 51

    def test_default_registry_template_ids(self) -> None:
        """默认注册表的 template_id 集合应包含全部内置模板。"""
        registry = build_default_registry()
        ids = set(registry.ids())
        assert ids == {
            "sma",
            "return",
            "return_std",
            "rsi",
            "macd",
            "kdj",
            "trendline",
            "price_level",
            "pattern_event",
            "trend_regime",
            "round_number_distance",
            "td_sequential",
            "price_gap",
            "atr",
            "volatility",
            "volume_ratio",
            "amount_ratio",
            "amount_volatility",
            "price_volume_corr",
            "pv_resonance",
            "high_low",
            "donchian_high",
            "donchian_low",
            "drawdown",
            "ma_deviation",
            "price_position_ir",
            "days_beyond_upper_lower",
            "breadth_ma_pct",
            "sharpe",
            "low_amplitude_momentum",
            "rsrs",
            "monthly_ma",
            "monthly_return",
            "pmi_momentum",
            "close_price",
            "change_pct",
            "days_down_up",
            "monthly_up_streak",
            "pe_percentile",
            "pb_percentile",
            "valuation_percentile",
            "constituent_turnover",
            "constituent_mainflow",
            "constituent_valuation",
            "macro_series",
            "market_series",
            "erp",
            "erp_percentile",
            "index_diffusion_ratio",
            "rrg_industry_match_score",
            "expr",
        }

    def test_retired_template_ids_are_gone(self) -> None:
        """按固定周期拆分的旧模板 ID 不再注册。"""
        registry = build_default_registry()
        retired = {
            "volume_ratio_17d",
            "volume_ratio_20d",
            "amount_ratio_20d",
            "low_amplitude_momentum_160d_70pct",
            "sharpe_60d",
            "volatility_17d",
            "volatility_20d",
            "ma60d_deviation",
            "drawdown_current",
            "max_drawdown_60d",
            "donchian_17d_high",
            "donchian_17d_low",
            "donchian_20d_high",
            "donchian_20d_low",
            "pmi_momentum_3m",
            "breadth_ma20_pct",
            "high_low_63d",
            "high_low_21d",
            "days_beyond_upper_lower_21d",
            "price_position_ir_60d",
            "monthly_ma_5m",
            "monthly_ma_10m",
            "monthly_return_2m",
            "monthly_return_3m",
        }
        assert not (retired & set(registry.ids()))

    def test_get_returns_correct_template(self) -> None:
        """get() 按 template_id 返回正确的模板。"""
        registry = build_default_registry()
        template = registry.get("volume_ratio")
        assert template is not None
        assert template.template_id == "volume_ratio"

    def test_get_returns_none_for_unknown(self) -> None:
        """get() 未知 template_id 返回 None。"""
        registry = build_default_registry()
        assert registry.get("unknown_factor") is None
        assert registry.get("volume_ratio_20d") is None

    def test_resolve_returns_instance(self) -> None:
        """resolve() 应按模板 ID 产出可执行实例。"""
        registry = build_default_registry()
        instance = registry.resolve("volume_ratio")
        assert instance.instance_id == "volume_ratio"
        assert instance.computer.spec.factor_id == "volume_ratio_20d"

    def test_register_rejects_duplicate(self) -> None:
        """重复登记同一 template_id 应报错。"""
        registry = build_default_registry()
        template = registry.get("close_price")
        assert template is not None
        with pytest.raises(ValueError):
            registry.register(template)

    def test_custom_registry_is_independent(self) -> None:
        """自定义注册表与默认注册表互不影响。"""
        registry = FactorTemplateRegistry()
        assert registry.all() == []
        assert len(build_default_registry().all()) == 51


# ─── LowAmplitudeMomentumComputer（低振幅条件动量）──────────────────────────────


class TestLowAmplitudeMomentumComputer:
    _computer = LowAmplitudeMomentumComputer()

    def test_spec(self) -> None:
        spec = self._computer.spec
        assert spec.factor_id == "low_amplitude_momentum_160d_70pct"
        assert spec.default_params == {"period": 160, "low_amplitude_ratio": 0.7}

    def test_lookback_covers_required_bars(self) -> None:
        """回望自然日必须容纳 period+1 根 bar：实测 161 根最多跨越 251 个自然日。

        单独计算本因子时回望窗口就是本模板的 ``lookback_days``，
        不足会直接返回 None，因此这里做回归保护。
        """
        spec = self._computer.spec
        assert spec.lookback_days >= 251
        # 不应无谓放大：注册表最大回望仍应由估值因子的 730 决定
        assert spec.lookback_days < 730

    def test_keeps_only_low_amplitude_days(self) -> None:
        """低振幅正收益日应保留，高振幅负收益日应被剔除。"""
        trade_date = date(2024, 6, 1)
        bars = {}
        close = 100.0
        # 第 0 日仅为第一笔日收益率提供前收盘基准。
        for day in range(161):
            if day:
                daily_return = 0.01 if day <= 112 else -0.01
                close *= 1 + daily_return
            amplitude = 0.01 if day <= 112 else 0.05
            half_range = (1 + amplitude) ** 0.5
            bars[("000300", trade_date - timedelta(days=160 - day))] = MockBar(
                close_price=close,
                high_price=close * half_range,
                low_price=close / half_range,
            )

        result = self._computer.compute("000300", trade_date, FactorContext(index_bars=bars))
        assert result.numeric == pytest.approx(112.0)
        assert result.payload["selected_days"] == 112
        assert result.payload["amplitude_cutoff"] == pytest.approx(1.0)

    def test_none_when_ohlc_history_is_insufficient(self) -> None:
        trade_date = date(2024, 6, 1)
        bars = _build_ohlc_bars("000300", trade_date, n_days=160)
        result = self._computer.compute("000300", trade_date, FactorContext(index_bars=bars))
        assert result.numeric is None

    def test_batch_matches_point(self) -> None:
        trade_date = date(2024, 6, 1)
        bars = _build_ohlc_bars("000300", trade_date, n_days=190)
        ctx = FactorContext(index_bars=bars)
        assert self._computer.compute_batch("000300", [trade_date], ctx)[trade_date] == self._computer.compute(
            "000300", trade_date, ctx
        )


# ─── SharpeComputer（风险调整动量）───────────────────────────────────────────────


class TestSharpeComputer:
    _computer = SharpeComputer()

    def test_spec(self) -> None:
        assert self._computer.spec.factor_id == "sharpe_60d"
        assert self._computer.spec.category == "momentum"

    def test_none_when_insufficient_data(self) -> None:
        """历史不足 61 条收盘价时应返回 None。"""
        trade_date = date(2024, 6, 1)
        bars = _build_index_bars("510300", trade_date, n_days=30)
        ctx = FactorContext(index_bars=bars)
        result = self._computer.compute("510300", trade_date, ctx)
        assert result.numeric is None

    def test_value_with_sufficient_data(self) -> None:
        """满足数据量时应返回正的风险调整动量（有波动的上涨序列）。"""
        trade_date = date(2024, 6, 1)
        # 构造有波动的上涨序列：整体上行但每日收益交替变化，避免波动率为 0
        bars = {}
        close = 100.0
        for i in range(65, 0, -1):
            dt = trade_date - timedelta(days=i)
            daily = 0.003 if i % 2 == 0 else 0.001
            close = close * (1 + daily)
            bars[("510300", dt)] = MockBar(close_price=round(close, 4))
        bars[("510300", trade_date)] = MockBar(close_price=round(close, 4))
        ctx = FactorContext(index_bars=bars)
        result = self._computer.compute("510300", trade_date, ctx)
        assert result.numeric is not None
        assert result.numeric > 0
        assert result.payload.get("return_pct") is not None
        assert result.payload.get("volatility_pct") is not None

    def test_windows_are_parameters(self) -> None:
        """收益窗口与波动率窗口都是可调参数，改变窗口会改变结果。"""
        trade_date = date(2024, 6, 1)
        bars = {}
        close = 100.0
        for i in range(65, 0, -1):
            dt = trade_date - timedelta(days=i)
            daily = 0.004 if i % 3 == 0 else -0.001
            close = close * (1 + daily)
            bars[("510300", dt)] = MockBar(close_price=round(close, 4))
        bars[("510300", trade_date)] = MockBar(close_price=round(close, 4))
        ctx = FactorContext(index_bars=bars)
        base = SharpeComputer(period=60, volatility_period=20).compute(
            "510300", trade_date, ctx
        )
        other = SharpeComputer(period=40, volatility_period=20).compute(
            "510300", trade_date, ctx
        )
        assert base.numeric is not None and other.numeric is not None
        assert base.numeric != other.numeric
        assert base.payload["period"] == 60
        assert other.payload["period"] == 40

    def test_batch_matches_point(self) -> None:
        """批量计算结果应与逐点计算一致。"""
        trade_date = date(2024, 6, 1)
        bars = {}
        close = 100.0
        for i in range(65, 0, -1):
            dt = trade_date - timedelta(days=i)
            daily = 0.003 if i % 2 == 0 else 0.001
            close = close * (1 + daily)
            bars[("510300", dt)] = MockBar(close_price=round(close, 4))
        bars[("510300", trade_date)] = MockBar(close_price=round(close, 4))
        ctx = FactorContext(index_bars=bars)
        point = self._computer.compute("510300", trade_date, ctx)
        batch = self._computer.compute_batch("510300", [trade_date], ctx)[trade_date]
        assert point.numeric == batch.numeric


# ─── MADeviationComputer（均线乖离率）──────────────────────────────────────────────


class TestMADeviationComputer:
    _computer = MADeviationComputer(period=60)

    def test_spec(self) -> None:
        assert self._computer.spec.factor_id == "ma60d_deviation"
        assert self._computer.spec.category == "technical"

    def test_none_when_insufficient_data(self) -> None:
        """历史不足 60 条收盘价时应返回 None。"""
        trade_date = date(2024, 6, 1)
        bars = _build_index_bars("510300", trade_date, n_days=30)
        ctx = FactorContext(index_bars=bars)
        result = self._computer.compute("510300", trade_date, ctx)
        assert result.numeric is None

    def test_positive_deviation_on_uptrend(self) -> None:
        """价格高于均线时乖离率为正。"""
        trade_date = date(2024, 6, 1)
        # 前 55 天横盘，后 10 天快速上涨 → 当前价高于 60 日均线
        bars = {}
        close = 100.0
        for i in range(65, 0, -1):
            dt = trade_date - timedelta(days=i)
            if i > 10:
                close = 100.0
            else:
                close = close * 1.01
            bars[("510300", dt)] = MockBar(close_price=round(close, 4))
        bars[("510300", trade_date)] = MockBar(close_price=round(close, 4))
        ctx = FactorContext(index_bars=bars)
        result = self._computer.compute("510300", trade_date, ctx)
        assert result.numeric is not None
        assert result.numeric > 0

    def test_batch_matches_point(self) -> None:
        """批量计算结果应与逐点计算一致。"""
        trade_date = date(2024, 6, 1)
        bars = _build_index_bars("510300", trade_date, n_days=65, daily_return=0.002)
        ctx = FactorContext(index_bars=bars)
        point = self._computer.compute("510300", trade_date, ctx)
        batch = self._computer.compute_batch("510300", [trade_date], ctx)[trade_date]
        assert point.numeric == batch.numeric


# ─── DrawdownComputer（N 日回撤 + 水下时间）───────────────────────────────────────


class TestDrawdownComputer:
    _computer = DrawdownComputer()

    def test_spec(self) -> None:
        assert self._computer.spec.factor_id == "drawdown_60d"
        assert self._computer.spec.category == "technical"

    def test_none_when_insufficient_data(self) -> None:
        """历史不足 60 条收盘价时应返回 None。"""
        trade_date = date(2024, 6, 1)
        bars = _build_index_bars("510300", trade_date, n_days=30)
        ctx = FactorContext(index_bars=bars)
        result = self._computer.compute("510300", trade_date, ctx)
        assert result.numeric is None
        assert result.payload.get("period") == 60

    def test_matches_window_formula(self) -> None:
        """默认 60 日口径等于 (当前收盘 − 窗口最高收盘) / 最高收盘 × 100。"""
        trade_date = date(2024, 6, 1)
        bars = _build_index_bars("510300", trade_date, n_days=80, daily_return=0.001)
        ctx = FactorContext(index_bars=bars)
        result = self._computer.compute("510300", trade_date, ctx)
        closes = sorted(
            (dt, v.close_price)
            for (code, dt), v in bars.items()
            if code == "510300" and dt <= trade_date
        )
        window = [p for _, p in closes][-60:]
        expected = round((window[-1] - max(window)) / max(window) * 100, 2)
        assert result.numeric == expected

    def test_period_controls_window(self) -> None:
        """周期参数决定回撤窗口：峰值落在 60 日之外时两个窗口取值不同。"""
        trade_date = date(2024, 6, 1)
        bars = {}
        # 前 200 天横盘在 150（仅落入 250 日窗口），最后 60 天从 100 涨到 120
        for i in range(260, 0, -1):
            dt = trade_date - timedelta(days=i)
            close = 150.0 if i > 60 else 100.0 + (60 - i) * (20.0 / 59)
            bars[("510300", dt)] = MockBar(close_price=close)
        bars[("510300", trade_date)] = MockBar(close_price=120.0)
        ctx = FactorContext(index_bars=bars)
        short = DrawdownComputer(period=60).compute("510300", trade_date, ctx)
        long = DrawdownComputer(period=250).compute("510300", trade_date, ctx)
        # 60 日窗口内当前价即峰值 → 0；250 日窗口含 150 的高点 → 约 -20
        assert short.numeric == 0.0
        assert long.numeric == -20.0

    def test_drawdown_at_peak_is_zero(self) -> None:
        """当前价处于窗口峰值时回撤应为 0。"""
        trade_date = date(2024, 6, 1)
        # 单调上涨 → 当前价即峰值
        bars = _build_index_bars("510300", trade_date, n_days=260, daily_return=0.001)
        ctx = FactorContext(index_bars=bars)
        result = DrawdownComputer(period=250).compute("510300", trade_date, ctx)
        assert result.numeric == 0.0
        assert result.payload.get("underwater_days") == 0

    def test_drawdown_negative_after_peak(self) -> None:
        """从峰值回落时回撤为负，且水下天数大于 0。"""
        trade_date = date(2024, 6, 1)
        # 前 230 天横盘，再 20 天上涨到峰值，最后 10 天下跌
        bars = {}
        for i in range(260, 0, -1):
            dt = trade_date - timedelta(days=i)
            if i > 30:
                close = 100.0
            elif i > 10:
                close = 100.0 + (30 - i) * 1.0  # 上涨到 120
            else:
                close = 120.0 - (10 - i) * 1.0  # 下跌到 110
            bars[("510300", dt)] = MockBar(close_price=close)
        bars[("510300", trade_date)] = MockBar(close_price=110.0)
        ctx = FactorContext(index_bars=bars)
        result = DrawdownComputer(period=250).compute("510300", trade_date, ctx)
        assert result.numeric is not None
        assert result.numeric < 0
        assert result.payload.get("underwater_days", 0) > 0

    def test_batch_matches_point(self) -> None:
        """批量计算结果应与逐点计算一致。"""
        trade_date = date(2024, 6, 1)
        bars = _build_index_bars("510300", trade_date, n_days=260, daily_return=0.001)
        ctx = FactorContext(index_bars=bars)
        dates = [trade_date - timedelta(days=i) for i in range(5)]
        batch = DrawdownComputer(period=250).compute_batch("510300", dates, ctx)
        for day in dates:
            point = DrawdownComputer(period=250).compute("510300", day, ctx)
            assert batch[day].numeric == point.numeric

    def test_rejects_period_below_two(self) -> None:
        """周期小于 2 不构成回撤窗口，构造即报错。"""
        with pytest.raises(ValueError):
            DrawdownComputer(period=1)


# ─── AmountRatioComputer（成交额量比）────────────────────────────────────────────


class TestAmountRatioComputer:
    _computer = AmountRatioComputer()

    def test_spec(self) -> None:
        assert self._computer.spec.factor_id == "amount_ratio_20d"
        assert self._computer.spec.category == "volume"

    def test_normal_compute(self) -> None:
        """正常场景：有足够历史成交额，量比应为正数。"""
        trade_date = date(2024, 6, 1)
        bars = {}
        for i in range(25, 0, -1):
            dt = trade_date - timedelta(days=i)
            bars[("510300", dt)] = MockBar(turnover=1000.0 + i)
        bars[("510300", trade_date)] = MockBar(turnover=3000.0)  # 当日放量
        ctx = FactorContext(index_bars=bars)
        result = self._computer.compute("510300", trade_date, ctx)
        assert result.numeric is not None
        assert result.numeric > 1.0

    def test_no_turnover_returns_none(self) -> None:
        """无成交额数据时应返回 None。"""
        ctx = FactorContext()
        result = self._computer.compute("510300", date(2024, 6, 1), ctx)
        assert result.numeric is None

    def test_batch_matches_point(self) -> None:
        """批量计算结果应与逐点计算一致。"""
        trade_date = date(2024, 6, 1)
        bars = {}
        for i in range(25, 0, -1):
            dt = trade_date - timedelta(days=i)
            bars[("510300", dt)] = MockBar(turnover=1000.0 + i)
        bars[("510300", trade_date)] = MockBar(turnover=3000.0)
        ctx = FactorContext(index_bars=bars)
        point = self._computer.compute("510300", trade_date, ctx)
        batch = self._computer.compute_batch("510300", [trade_date], ctx)[trade_date]
        assert point.numeric == batch.numeric

    def test_period_changes_average_window(self) -> None:
        """周期参数同时作用于逐点与批量实现。"""
        trade_date = date(2024, 6, 1)
        bars = {}
        for i in range(25, 0, -1):
            dt = trade_date - timedelta(days=i)
            bars[("510300", dt)] = MockBar(turnover=1000.0 + i * 10)
        bars[("510300", trade_date)] = MockBar(turnover=5000.0)
        ctx = FactorContext(index_bars=bars)
        short = AmountRatioComputer(period=5)
        long = AmountRatioComputer(period=20)
        short_point = short.compute("510300", trade_date, ctx).numeric
        long_point = long.compute("510300", trade_date, ctx).numeric
        assert short_point is not None and long_point is not None
        assert short_point != long_point
        assert short.compute_batch("510300", [trade_date], ctx)[trade_date].numeric == short_point
        assert long.compute_batch("510300", [trade_date], ctx)[trade_date].numeric == long_point


# ─── PMIMomentumComputer（PMI 动量）──────────────────────────────────────────────


class TestPMIMomentumComputer:
    _computer = PMIMomentumComputer()

    def test_spec(self) -> None:
        assert self._computer.spec.factor_id == "pmi_momentum_3m"
        assert self._computer.spec.category == "macro"

    def test_none_when_no_macro(self) -> None:
        """无 PMI 数据时应返回 None。"""
        ctx = FactorContext()
        result = self._computer.compute("000300", date(2024, 6, 1), ctx)
        assert result.numeric is None

    def test_positive_momentum_when_pmi_rising(self) -> None:
        """PMI 上升时动量为正。"""
        trade_date = date(2024, 6, 1)
        ctx = FactorContext(
            macro_indicators={
                "pmi": {
                    "2023-03-01": 49.0,
                    "2023-04-01": 49.5,
                    "2023-05-01": 50.0,
                    "2023-06-01": 50.5,
                    "2024-05-01": 51.5,
                }
            }
        )
        result = self._computer.compute("000300", trade_date, ctx)
        assert result.numeric is not None
        assert result.numeric > 0

    def test_market_level_factor(self) -> None:
        """同一交易日不同指数返回相同值。"""
        trade_date = date(2024, 6, 1)
        ctx = FactorContext(
            macro_indicators={
                "pmi": {
                    "2023-03-01": 49.0,
                    "2024-05-01": 51.0,
                }
            }
        )
        r1 = self._computer.compute("000300", trade_date, ctx)
        r2 = self._computer.compute("399673", trade_date, ctx)
        assert r1.numeric == r2.numeric

    def test_months_is_parameter(self) -> None:
        """回看月数决定基准期，1 个月与 3 个月动量不同。"""
        trade_date = date(2024, 6, 1)
        ctx = FactorContext(
            macro_indicators={
                "pmi": {
                    "2024-01-01": 48.0,
                    "2024-02-01": 49.0,
                    "2024-04-01": 50.0,
                    "2024-05-01": 51.5,
                }
            }
        )
        one = PMIMomentumComputer(months=1).compute("000300", trade_date, ctx)
        three = PMIMomentumComputer(months=3).compute("000300", trade_date, ctx)
        # 1 个月基准 = 2024-04-01(50.0) → 1.5；3 个月基准 = 2024-02-01(49.0) → 2.5
        assert one.numeric == 1.5
        assert three.numeric == 2.5


# ─── BreadthMAComputer（市场宽度）─────────────────────────────────────────────────


class TestBreadthMAComputer:
    _computer = BreadthMAComputer()

    def test_spec(self) -> None:
        assert self._computer.spec.factor_id == "breadth_ma20_pct"
        assert self._computer.spec.market_scope is True
        assert self._computer.spec.value_shape == "market"

    def test_all_above_ma20(self) -> None:
        """全部指数站上 MA20 时宽度为 100。"""
        trade_date = date(2024, 6, 1)
        bars = {}
        for code in ("000300", "399673", "931743"):
            # 单调上涨 → 全部高于 MA20
            close = 100.0
            for i in range(25, 0, -1):
                dt = trade_date - timedelta(days=i)
                bars[(code, dt)] = MockBar(close_price=round(close, 4))
                close = close * 1.005
            bars[(code, trade_date)] = MockBar(close_price=round(close, 4))
        ctx = FactorContext(index_bars=bars)
        result = self._computer.compute("000300", trade_date, ctx)
        assert result.numeric == 100.0
        assert result.payload.get("valid_indexes") == 3

    def test_half_above_ma20(self) -> None:
        """一半指数高于 MA20 时宽度约 50。"""
        trade_date = date(2024, 6, 1)
        bars = {}
        # 指数 A 上涨（高于 MA20）
        close = 100.0
        for i in range(25, 0, -1):
            dt = trade_date - timedelta(days=i)
            bars[("000300", dt)] = MockBar(close_price=round(close, 4))
            close = close * 1.005
        bars[("000300", trade_date)] = MockBar(close_price=round(close, 4))
        # 指数 B 横盘后当日小跌（当日收盘低于 MA20）
        bars[("399673", trade_date)] = MockBar(close_price=98.0)
        for i in range(25, 0, -1):
            dt = trade_date - timedelta(days=i)
            bars[("399673", dt)] = MockBar(close_price=99.0)
        ctx = FactorContext(index_bars=bars)
        result = self._computer.compute("000300", trade_date, ctx)
        assert result.numeric is not None
        assert 40.0 < result.numeric < 60.0

    def test_no_data_returns_none(self) -> None:
        """无任何指数数据时应返回 None。"""
        ctx = FactorContext()
        result = self._computer.compute("000300", date(2024, 6, 1), ctx)
        assert result.numeric is None

    def test_batch_matches_point(self) -> None:
        """批量计算结果应与逐点计算一致。"""
        trade_date = date(2024, 6, 1)
        bars = {}
        for code in ("000300", "399673"):
            close = 100.0
            for i in range(25, 0, -1):
                dt = trade_date - timedelta(days=i)
                bars[(code, dt)] = MockBar(close_price=round(close, 4))
                close = close * 1.005
            bars[(code, trade_date)] = MockBar(close_price=round(close, 4))
        ctx = FactorContext(index_bars=bars)
        point = self._computer.compute("000300", trade_date, ctx)
        batch = self._computer.compute_batch("000300", [trade_date], ctx)[trade_date]
        assert point.numeric == batch.numeric


# ─── P1 因子（Tushare 因子库口径）──────────────────────────────────────────────


class TestRsrsComputer:
    """RSRS 阻力支撑相对强度因子。"""

    _TRADE_DATE = date(2024, 6, 3)

    def test_spec(self) -> None:
        """元数据应为动量类指数级因子，回望窗口按 n + m − 1 个交易日推导。"""
        spec = RsrsComputer().spec
        assert spec.factor_id == "rsrs"
        assert spec.category == "momentum"
        assert spec.required_data == ["index_bars"]
        assert spec.lookback_days == 447

    def test_lookback_stays_within_backtest_warmup(self) -> None:
        """最大合法参数组合的回望仍不超过回测固定预热窗口（730 天）。"""
        assert RsrsComputer(n=40, m=400).spec.lookback_days <= 730

    def test_none_when_insufficient_history(self) -> None:
        """不足 N + M − 1 条高低价时返回 None。"""
        ctx = FactorContext(index_bars=_build_ohlc_bars("000300", self._TRADE_DATE, 200))
        result = RsrsComputer().compute("000300", self._TRADE_DATE, ctx)
        assert result.numeric is None
        assert "不足" in result.payload["reason"]

    def test_none_when_high_low_missing(self) -> None:
        """高/低价缺失（未回补 OHLC）时返回 None 而不是零值。"""
        ctx = FactorContext(
            index_bars=_build_index_bars("000300", self._TRADE_DATE, 600)
        )
        result = RsrsComputer().compute("000300", self._TRADE_DATE, ctx)
        assert result.numeric is None
        assert "缺少有效最高价/最低价数据" in result.payload["reason"]

    def test_value_with_sufficient_data(self) -> None:
        """数据充足时输出无量纲标准分，并记录修正斜率与窗口统计量。"""
        ctx = FactorContext(index_bars=_build_ohlc_bars("000300", self._TRADE_DATE, 600))
        result = RsrsComputer().compute("000300", self._TRADE_DATE, ctx)
        assert result.numeric is not None
        assert -6.0 < result.numeric < 6.0
        assert result.payload["n"] == 18
        assert result.payload["m"] == 250
        assert result.payload["std"] > 0

    def test_batch_matches_point(self) -> None:
        """批量计算结果应与逐点计算完全一致（共用同一实现）。"""
        ctx = FactorContext(index_bars=_build_ohlc_bars("000300", self._TRADE_DATE, 600))
        computer = RsrsComputer()
        dates = [
            self._TRADE_DATE - timedelta(days=1),
            self._TRADE_DATE,
        ]
        batch = computer.compute_batch("000300", dates, ctx)
        for trade_date in dates:
            point = computer.compute("000300", trade_date, ctx)
            assert point.numeric == batch[trade_date].numeric


class TestReturnStdComputer:
    """N 日日收益率标准差因子（不年化）。"""

    _TRADE_DATE = date(2024, 6, 3)

    def test_spec(self) -> None:
        """元数据应为波动率类指数级因子。"""
        spec = ReturnStdComputer(period=63).spec
        assert spec.factor_id == "return_std_63d"
        assert spec.category == "volatility"
        assert spec.required_data == ["index_bars"]

    def test_none_when_insufficient_history(self) -> None:
        """不足 period + 1 条收盘价时返回 None。"""
        ctx = FactorContext(
            index_bars=_build_index_bars("000300", self._TRADE_DATE, 30)
        )
        result = ReturnStdComputer(period=63).compute("000300", self._TRADE_DATE, ctx)
        assert result.numeric is None

    def test_zero_for_constant_returns(self) -> None:
        """等差数列收益率为常数时标准差为 0。"""
        ctx = FactorContext(
            index_bars=_build_index_bars("000300", self._TRADE_DATE, 80)
        )
        result = ReturnStdComputer(period=63).compute("000300", self._TRADE_DATE, ctx)
        assert result.numeric == 0.0
        assert result.payload["sample_count"] == 63

    def test_not_annualized(self) -> None:
        """未做 sqrt(252) 年化：口径应与交易日波动率同量级（< 5%）。"""
        ctx = FactorContext(index_bars=_build_ohlc_bars("000300", self._TRADE_DATE, 200))
        result = ReturnStdComputer(period=63).compute("000300", self._TRADE_DATE, ctx)
        assert result.numeric is not None
        assert 0.0 < result.numeric < 5.0

    def test_batch_matches_point(self) -> None:
        """批量计算结果应与逐点计算一致。"""
        ctx = FactorContext(index_bars=_build_ohlc_bars("000300", self._TRADE_DATE, 200))
        computer = ReturnStdComputer(period=63)
        dates = [self._TRADE_DATE - timedelta(days=1), self._TRADE_DATE]
        batch = computer.compute_batch("000300", dates, ctx)
        for trade_date in dates:
            assert computer.compute("000300", trade_date, ctx).numeric == batch[
                trade_date
            ].numeric


class TestHighLowRangeComputer:
    """N 日区间宽度因子。"""

    _TRADE_DATE = date(2024, 6, 3)

    def test_spec(self) -> None:
        """元数据应为波动率类，factor_id 带窗口后缀。"""
        assert HighLowRangeComputer(period=63).spec.factor_id == "high_low_63d"
        assert HighLowRangeComputer(period=21).spec.factor_id == "high_low_21d"
        assert HighLowRangeComputer(period=21).spec.category == "volatility"

    def test_none_when_insufficient_history(self) -> None:
        """不足窗口长度时返回 None。"""
        ctx = FactorContext(
            index_bars=_build_index_bars("000300", self._TRADE_DATE, 10)
        )
        assert HighLowRangeComputer(period=21).compute(
            "000300", self._TRADE_DATE, ctx
        ).numeric is None

    def test_monotone_series_width(self) -> None:
        """单调上涨 21 日的区间宽度应等于两端比值。"""
        ctx = FactorContext(
            index_bars=_build_index_bars(
                "000300", self._TRADE_DATE, 21, base_close=100.0, daily_return=0.01
            )
        )
        result = HighLowRangeComputer(period=21).compute(
            "000300", self._TRADE_DATE, ctx
        )
        expected = round((100.0 * 1.01**20 - 100.0) / 100.0 * 100, 4)
        assert result.numeric == expected
        assert result.payload["sample_count"] == 21

    def test_longer_window_not_narrower(self) -> None:
        """更长窗口的区间宽度不应小于更短窗口（窗口为区间包含关系）。"""
        ctx = FactorContext(index_bars=_build_ohlc_bars("000300", self._TRADE_DATE, 200))
        short = HighLowRangeComputer(period=21).compute("000300", self._TRADE_DATE, ctx)
        long = HighLowRangeComputer(period=63).compute("000300", self._TRADE_DATE, ctx)
        assert short.numeric is not None
        assert long.numeric is not None
        assert long.numeric >= short.numeric

    def test_batch_matches_point(self) -> None:
        """批量计算结果应与逐点计算一致。"""
        ctx = FactorContext(index_bars=_build_ohlc_bars("000300", self._TRADE_DATE, 200))
        computer = HighLowRangeComputer(period=63)
        dates = [self._TRADE_DATE - timedelta(days=1), self._TRADE_DATE]
        batch = computer.compute_batch("000300", dates, ctx)
        for trade_date in dates:
            assert computer.compute("000300", trade_date, ctx).numeric == batch[
                trade_date
            ].numeric


class TestDaysBeyondUpperLowerComputer:
    """超越均值 ± 标准差天数差因子。"""

    _TRADE_DATE = date(2024, 6, 3)

    def test_spec(self) -> None:
        """元数据应为技术类指数级因子。"""
        spec = DaysBeyondUpperLowerComputer(period=21).spec
        assert spec.factor_id == "days_beyond_upper_lower_21d"
        assert spec.category == "technical"

    def test_none_when_insufficient_history(self) -> None:
        """不足窗口长度时返回 None。"""
        ctx = FactorContext(
            index_bars=_build_index_bars("000300", self._TRADE_DATE, 10)
        )
        assert DaysBeyondUpperLowerComputer(period=21).compute(
            "000300", self._TRADE_DATE, ctx
        ).numeric is None

    def _flat_series_with_final_close(self, final_close: float) -> FactorContext:
        """构造 20 日横盘 + 末日异动的窗口（用于制造非对称分布）。"""
        bars = {}
        for i in range(20, -1, -1):
            dt = self._TRADE_DATE - timedelta(days=i)
            bars[("000300", dt)] = MockBar(close_price=100.0)
        bars[("000300", self._TRADE_DATE)] = MockBar(close_price=final_close)
        return FactorContext(index_bars=bars)

    def test_symmetric_trend_has_zero_net_days(self) -> None:
        """单调趋势的分布左右对称，两侧天数相抵为 0（该因子衡量的是非对称性）。"""
        ctx = FactorContext(
            index_bars=_build_index_bars(
                "000300", self._TRADE_DATE, 21, daily_return=0.01
            )
        )
        result = DaysBeyondUpperLowerComputer(period=21).compute(
            "000300", self._TRADE_DATE, ctx
        )
        assert result.numeric == 0.0
        assert result.payload["above"] == result.payload["below"]

    def test_upward_spike_is_positive(self) -> None:
        """末日向上异动：价格上探均值+标准差，天数差为正。"""
        ctx = self._flat_series_with_final_close(130.0)
        result = DaysBeyondUpperLowerComputer(period=21).compute(
            "000300", self._TRADE_DATE, ctx
        )
        assert result.numeric == 1.0
        assert result.payload["above"] == 1
        assert result.payload["below"] == 0

    def test_downward_spike_is_negative(self) -> None:
        """末日向下异动：价格跌破均值−标准差，天数差为负。"""
        ctx = self._flat_series_with_final_close(70.0)
        result = DaysBeyondUpperLowerComputer(period=21).compute(
            "000300", self._TRADE_DATE, ctx
        )
        assert result.numeric == -1.0
        assert result.payload["above"] == 0
        assert result.payload["below"] == 1

    def test_batch_matches_point(self) -> None:
        """批量计算结果应与逐点计算一致。"""
        ctx = FactorContext(index_bars=_build_ohlc_bars("000300", self._TRADE_DATE, 200))
        computer = DaysBeyondUpperLowerComputer(period=21)
        dates = [self._TRADE_DATE - timedelta(days=1), self._TRADE_DATE]
        batch = computer.compute_batch("000300", dates, ctx)
        for trade_date in dates:
            assert computer.compute("000300", trade_date, ctx).numeric == batch[
                trade_date
            ].numeric


class TestPricePositionIrComputer:
    """日内位置信息比率因子。"""

    _TRADE_DATE = date(2024, 6, 3)

    def test_spec(self) -> None:
        """元数据应为动量类指数级因子。"""
        spec = PricePositionIrComputer(period=60).spec
        assert spec.factor_id == "price_position_ir_60d"
        assert spec.category == "momentum"

    def test_none_when_ohlc_missing(self) -> None:
        """缺少开盘价时返回 None（未回补 OHLC 的真实场景）。"""
        ctx = FactorContext(
            index_bars=_build_index_bars("000300", self._TRADE_DATE, 200)
        )
        result = PricePositionIrComputer(period=60).compute(
            "000300", self._TRADE_DATE, ctx
        )
        assert result.numeric is None

    def test_value_with_sufficient_data(self) -> None:
        """数据充足时输出信息比率（均值/标准差）。"""
        ctx = FactorContext(index_bars=_build_ohlc_bars("000300", self._TRADE_DATE, 200))
        result = PricePositionIrComputer(period=60).compute(
            "000300", self._TRADE_DATE, ctx
        )
        assert result.numeric is not None
        assert result.payload["sample_count"] == 60
        assert result.payload["std_ratio"] > 0

    def test_flat_intraday_range_skipped(self) -> None:
        """high == low 的交易日全部跳过时，有效样本不足应返回 None。"""
        bars = _build_ohlc_bars("000300", self._TRADE_DATE, 200)
        for key, bar in bars.items():
            bar.high_price = bar.close_price
            bar.low_price = bar.close_price
        ctx = FactorContext(index_bars=bars)
        result = PricePositionIrComputer(period=60).compute(
            "000300", self._TRADE_DATE, ctx
        )
        assert result.numeric is None
        assert "有效日内位置样本不足" in result.payload["reason"]

    def test_batch_matches_point(self) -> None:
        """批量计算结果应与逐点计算一致。"""
        ctx = FactorContext(index_bars=_build_ohlc_bars("000300", self._TRADE_DATE, 200))
        computer = PricePositionIrComputer(period=60)
        dates = [self._TRADE_DATE - timedelta(days=1), self._TRADE_DATE]
        batch = computer.compute_batch("000300", dates, ctx)
        for trade_date in dates:
            assert computer.compute("000300", trade_date, ctx).numeric == batch[
                trade_date
            ].numeric


class TestDaysDownUpComputer:
    """连续涨跌天数差因子。"""

    _TRADE_DATE = date(2024, 6, 3)

    def test_spec(self) -> None:
        """元数据应为动量类指数级因子。"""
        spec = DaysDownUpComputer().spec
        assert spec.factor_id == "days_down_up"
        assert spec.category == "momentum"
        assert spec.lookback_days == 120

    def test_none_when_insufficient_history(self) -> None:
        """不足 2 条收盘价时返回 None。"""
        ctx = FactorContext(
            index_bars={("000300", self._TRADE_DATE): MockBar(close_price=100.0)}
        )
        assert DaysDownUpComputer().compute(
            "000300", self._TRADE_DATE, ctx
        ).numeric is None

    def test_consecutive_up_days(self) -> None:
        """连续上涨 n 天后取值应为 n − 1。"""
        ctx = FactorContext(
            index_bars=_build_index_bars(
                "000300", self._TRADE_DATE, 10, daily_return=0.01
            )
        )
        result = DaysDownUpComputer().compute("000300", self._TRADE_DATE, ctx)
        assert result.numeric == 8.0
        assert result.payload["up_days"] == 9
        assert result.payload["down_days"] == 0

    def test_consecutive_down_days(self) -> None:
        """连续下跌 n 天后取值应为 n − 1（取绝对值）。"""
        ctx = FactorContext(
            index_bars=_build_index_bars(
                "000300", self._TRADE_DATE, 10, daily_return=-0.01
            )
        )
        result = DaysDownUpComputer().compute("000300", self._TRADE_DATE, ctx)
        assert result.numeric == 8.0
        assert result.payload["down_days"] == 9

    def test_flat_day_breaks_streak(self) -> None:
        """平盘不延续连涨/连跌计数，当日取值为 −1。"""
        bars = _build_index_bars("000300", self._TRADE_DATE, 10, daily_return=0.01)
        prev_date = self._TRADE_DATE - timedelta(days=1)
        bars[("000300", self._TRADE_DATE)] = MockBar(
            close_price=bars[("000300", prev_date)].close_price
        )
        ctx = FactorContext(index_bars=bars)
        result = DaysDownUpComputer().compute("000300", self._TRADE_DATE, ctx)
        assert result.numeric == -1.0
        assert result.payload["up_days"] == 0
        assert result.payload["down_days"] == 0

    def test_batch_matches_point(self) -> None:
        """批量计算结果应与逐点计算一致。"""
        ctx = FactorContext(index_bars=_build_ohlc_bars("000300", self._TRADE_DATE, 200))
        computer = DaysDownUpComputer()
        dates = [self._TRADE_DATE - timedelta(days=1), self._TRADE_DATE]
        batch = computer.compute_batch("000300", dates, ctx)
        for trade_date in dates:
            assert computer.compute("000300", trade_date, ctx).numeric == batch[
                trade_date
            ].numeric
