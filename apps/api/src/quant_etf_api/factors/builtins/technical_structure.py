"""技术结构因子：趋势线、水平支撑阻挡、形态事件、趋势环境、整数关口与 TD 序列。

几何判定全部委托 ``domain/technical``，与指数 K 线叠加接口共用同一口径。每个模板以
``output`` 参数选择数值分量；同一上下文内参数相同（不计 output）的实例共享一次逐日状态
计算（``FactorContext.memo``）。计算只使用以目标日结尾的固定尾部窗口，实时短上下文与
回测长上下文结果一致；缺少最高价、最低价时不出值，不用收盘价顶替。
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from quant_etf_api.domain.technical.levels import LevelParams, compute_levels, level_outputs
from quant_etf_api.domain.technical.patterns import PatternParams, detect_patterns
from quant_etf_api.domain.technical.regime import (
    regime_required_bars,
    round_number_distance_pct,
    trend_regime,
)
from quant_etf_api.domain.technical.series import PriceSeries
from quant_etf_api.domain.technical.td_sequential import (
    TD_OUTPUTS,
    td_required_bars,
    td_sequential,
)
from quant_etf_api.domain.technical.trendlines import (
    TrendlineParams,
    fit_trendline,
    trendline_outputs,
)
from quant_etf_api.factors.base import (
    FactorContext,
    FactorSpec,
    FactorValue,
    index_on,
    period_lookback_days,
)

_OHLC_FIELDS = ("high_price", "low_price", "close_price")
_VERSION = "1.0.0"
_DIGITS = 6


@dataclass(frozen=True)
class _CleanSeries:
    """按指数缓存的已清洗序列。

    Attributes:
        dates: 升序交易日。
        series: 高低收序列；只用收盘价的模板高低价等于收盘价。
    """

    dates: list[date]
    series: PriceSeries | None


def _positive(value: Any) -> float | None:
    """把原始字段转为正的有限浮点数，否则返回 None。"""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number <= 0:
        return None
    return number


def _ohlc_series(index_code: str, ctx: FactorContext) -> _CleanSeries:
    """取高低收齐全且合法（正有限、最高价不低于最低价）的日线序列（上下文内缓存）。"""

    def _build() -> _CleanSeries:
        dates_raw, rows = ctx.series(index_code, _OHLC_FIELDS)
        dates: list[date] = []
        highs: list[float] = []
        lows: list[float] = []
        closes: list[float] = []
        for row_date, (high, low, close) in zip(dates_raw, rows):
            h, lo, c = _positive(high), _positive(low), _positive(close)
            if h is None or lo is None or c is None or h < lo:
                continue
            dates.append(row_date)
            highs.append(h)
            lows.append(lo)
            closes.append(c)
        return _CleanSeries(dates, PriceSeries(highs, lows, closes) if dates else None)

    return ctx.memo(("tech_struct_ohlc", index_code), _build)


def _close_series(index_code: str, ctx: FactorContext) -> _CleanSeries:
    """取收盘价合法的日线序列（上下文内缓存）。"""

    def _build() -> _CleanSeries:
        dates_raw, closes_raw = ctx.closes(index_code)
        dates: list[date] = []
        closes: list[float] = []
        for row_date, close in zip(dates_raw, closes_raw):
            c = _positive(close)
            if c is None:
                continue
            dates.append(row_date)
            closes.append(c)
        return _CleanSeries(dates, PriceSeries(closes, closes, closes) if dates else None)

    return ctx.memo(("tech_struct_close", index_code), _build)


class _StructureComputer:
    """技术结构计算器公共流程：定位目标日、检查窗口、复用逐日状态、取输出分量。"""

    template_id = ""
    outputs: tuple[str, ...] = ()
    uses_ohlc = True

    def __init__(self, params: dict[str, Any], output: str) -> None:
        """初始化公共字段。

        Args:
            params: 除 output 外的规范化参数。
            output: 输出分量名。

        Raises:
            ValueError: output 不在可选分量中。
        """
        if self.outputs and output not in self.outputs:
            raise ValueError(f"{self.template_id} output 必须是 {list(self.outputs)} 之一")
        self._params = dict(params)
        self._output = output
        self._params_key = tuple(sorted(self._params.items()))

    # ── 子类实现 ──────────────────────────────────────────────
    @property
    def required_bars(self) -> int:
        """目标日（含）向前所需的 K 线根数。"""
        raise NotImplementedError

    def _evaluate(self, series: PriceSeries, t: int) -> dict[str, float | None] | None:
        """计算目标日全部分量；无法形成结构时返回 None。"""
        raise NotImplementedError

    def _spec_fields(self) -> tuple[str, str, str]:
        """返回 (factor_id, 展示名, 说明)。"""
        raise NotImplementedError

    # ── 公共流程 ──────────────────────────────────────────────
    @property
    def spec(self) -> FactorSpec:
        """返回因子元数据。"""
        factor_id, name, description = self._spec_fields()
        return FactorSpec(
            factor_id=factor_id,
            name=name,
            category="technical",
            version=_VERSION,
            description=description,
            required_data=["index_bars"],
            lookback_days=period_lookback_days(self.required_bars),
        )

    def compute(self, index_code: str, trade_date: date, ctx: FactorContext) -> FactorValue:
        """计算单个交易日的因子值。"""
        return self.compute_batch(index_code, [trade_date], ctx)[trade_date]

    def compute_batch(
        self, index_code: str, dates: list[date], ctx: FactorContext
    ) -> dict[date, FactorValue]:
        """批量计算多个交易日的因子值。"""
        clean = _ohlc_series(index_code, ctx) if self.uses_ohlc else _close_series(index_code, ctx)
        states: dict[date, dict[str, float | None] | str] = ctx.memo(
            ("tech_struct_state", self.template_id, index_code, self._params_key), dict
        )
        factor_id = self.spec.factor_id
        result: dict[date, FactorValue] = {}
        for trade_date in dates:
            state = states.get(trade_date)
            if state is None:
                state = self._state_for(clean, trade_date)
                states[trade_date] = state
            if isinstance(state, str):
                result[trade_date] = FactorValue(
                    factor_id=factor_id, numeric=None, payload={"reason": state}
                )
                continue
            value = state.get(self._output)
            payload: dict[str, Any] = {**self._params, "output": self._output}
            if value is None:
                payload["reason"] = "当前不存在对应结构"
            result[trade_date] = FactorValue(
                factor_id=factor_id,
                numeric=None if value is None else round(float(value), _DIGITS),
                payload=payload,
            )
        return result

    def _state_for(self, clean: _CleanSeries, trade_date: date) -> dict[str, float | None] | str:
        """计算目标日全部分量，失败时返回缺失原因字符串。"""
        kind = "高低收" if self.uses_ohlc else "收盘价"
        t = index_on(clean.dates, trade_date)
        if t is None or clean.series is None:
            return f"当日{kind}缺失"
        if t + 1 < self.required_bars:
            return f"{kind}数据不足 {self.required_bars} 条"
        outputs = self._evaluate(clean.series, t)
        if outputs is None:
            return "窗口内未形成对应结构"
        return outputs


class TrendlineComputer(_StructureComputer):
    """趋势线几何状态因子。"""

    template_id = "trendline"
    outputs = (
        "slope_pct_per_day",
        "distance_pct",
        "touch_count",
        "bars_since_touch",
        "valid",
        "broken",
    )

    def __init__(
        self,
        direction: str = "up",
        window: int = 120,
        swing_span: int = 5,
        tolerance_pct: float = 1.0,
        break_pct: float = 2.0,
        min_touches: int = 3,
        output: str = "distance_pct",
    ) -> None:
        """初始化趋势线因子。

        Raises:
            ValueError: 参数非法。
        """
        self._domain = TrendlineParams(
            direction=direction,
            window=int(window),
            span=int(swing_span),
            tolerance_pct=float(tolerance_pct),
            break_pct=float(break_pct),
            min_touches=int(min_touches),
        )
        super().__init__(
            {
                "direction": direction,
                "window": int(window),
                "swing_span": int(swing_span),
                "tolerance_pct": float(tolerance_pct),
                "break_pct": float(break_pct),
                "min_touches": int(min_touches),
            },
            output,
        )

    @property
    def required_bars(self) -> int:
        """窗口长度。"""
        return self._domain.window

    def _evaluate(self, series: PriceSeries, t: int) -> dict[str, float | None] | None:
        """计算趋势线全部分量。"""
        state = fit_trendline(series, t, self._domain)
        if state is None:
            return None
        return dict(trendline_outputs(series, state))

    def _spec_fields(self) -> tuple[str, str, str]:
        """返回元数据字段。"""
        p = self._domain
        return (
            f"trendline_{p.direction}_{p.window}_{p.span}_{self._output}",
            f"趋势线({p.direction},{p.window}/{p.span}) {self._output}",
            "由已确认摆动点构造的上升 / 下降趋势线的斜率、距离、触点数、有效与破位状态。",
        )


class PriceLevelComputer(_StructureComputer):
    """水平支撑与阻挡状态因子。"""

    template_id = "price_level"
    outputs = (
        "support_distance_pct",
        "resistance_distance_pct",
        "support_touches",
        "resistance_touches",
        "breakout_distance_pct",
        "role_state",
    )

    def __init__(
        self,
        window: int = 250,
        swing_span: int = 5,
        tolerance_pct: float = 1.5,
        break_pct: float = 2.0,
        output: str = "support_distance_pct",
    ) -> None:
        """初始化水平区域因子。

        Raises:
            ValueError: 参数非法。
        """
        self._domain = LevelParams(
            window=int(window),
            span=int(swing_span),
            tolerance_pct=float(tolerance_pct),
            break_pct=float(break_pct),
        )
        super().__init__(
            {
                "window": int(window),
                "swing_span": int(swing_span),
                "tolerance_pct": float(tolerance_pct),
                "break_pct": float(break_pct),
            },
            output,
        )

    @property
    def required_bars(self) -> int:
        """窗口长度。"""
        return self._domain.window

    def _evaluate(self, series: PriceSeries, t: int) -> dict[str, float | None] | None:
        """计算水平区域全部分量。"""
        state = compute_levels(series, t, self._domain)
        if state is None:
            return None
        return level_outputs(series, state)

    def _spec_fields(self) -> tuple[str, str, str]:
        """返回元数据字段。"""
        p = self._domain
        return (
            f"price_level_{p.window}_{p.span}_{self._output}",
            f"水平支撑阻挡({p.window}/{p.span}) {self._output}",
            "摆动点聚类形成的水平区域：最近支撑 / 阻挡距离与触达次数、穿越幅度与角色互换状态。",
        )


class PatternEventComputer(_StructureComputer):
    """有顺序的形态与事件链状态因子（0 / 1）。"""

    template_id = "pattern_event"
    outputs = (
        "pullback_hold",
        "breakout_retest_hold",
        "support_break_reclaim",
        "double_top_confirmed",
        "double_bottom_confirmed",
    )

    def __init__(
        self,
        window: int = 250,
        swing_span: int = 5,
        tolerance_pct: float = 1.5,
        break_pct: float = 2.0,
        event_window: int = 10,
        output: str = "breakout_retest_hold",
    ) -> None:
        """初始化形态事件因子。

        Raises:
            ValueError: 参数非法。
        """
        self._domain = PatternParams(
            window=int(window),
            span=int(swing_span),
            tolerance_pct=float(tolerance_pct),
            break_pct=float(break_pct),
            event_window=int(event_window),
        )
        super().__init__(
            {
                "window": int(window),
                "swing_span": int(swing_span),
                "tolerance_pct": float(tolerance_pct),
                "break_pct": float(break_pct),
                "event_window": int(event_window),
            },
            output,
        )

    @property
    def required_bars(self) -> int:
        """窗口长度。"""
        return self._domain.window

    def _evaluate(self, series: PriceSeries, t: int) -> dict[str, float | None] | None:
        """计算全部事件状态。"""
        events = detect_patterns(series, t, self._domain)
        if events is None:
            return None
        return {kind: 1.0 if event is not None else 0.0 for kind, event in events.items()}

    def _spec_fields(self) -> tuple[str, str, str]:
        """返回元数据字段。"""
        p = self._domain
        return (
            f"pattern_event_{p.window}_{p.span}_{p.event_window}_{self._output}",
            f"形态事件({p.window}/{p.span}/{p.event_window}) {self._output}",
            "突破回踩站稳、跌破收回、趋势线回踩站稳、双顶 / 双底颈线确认的 0/1 状态。",
        )


class TrendRegimeComputer(_StructureComputer):
    """趋势与横盘环境强度因子。"""

    template_id = "trend_regime"
    outputs = ("trend_strength", "range_strength")
    uses_ohlc = False

    def __init__(
        self, period: int = 60, smooth_period: int = 1, output: str = "trend_strength"
    ) -> None:
        """初始化趋势环境因子。

        Raises:
            ValueError: 参数非法。
        """
        if int(period) < 2 or int(smooth_period) < 1:
            raise ValueError("trend_regime 周期参数越界")
        self._period = int(period)
        self._smooth = int(smooth_period)
        super().__init__({"period": self._period, "smooth_period": self._smooth}, output)

    @property
    def required_bars(self) -> int:
        """回望窗口加 EMA 预热。"""
        return regime_required_bars(self._period, self._smooth)

    def _evaluate(self, series: PriceSeries, t: int) -> dict[str, float | None] | None:
        """计算趋势与横盘强度。"""
        values = trend_regime(series.closes, t, self._period, self._smooth)
        return dict(values) if values is not None else None

    def _spec_fields(self) -> tuple[str, str, str]:
        """返回元数据字段。"""
        return (
            f"trend_regime_{self._period}_{self._smooth}_{self._output}",
            f"趋势环境({self._period}/{self._smooth}) {self._output}",
            "带符号效率比衡量趋势强度，1 - R² 衡量横盘强度。",
        )


class RoundNumberDistanceComputer(_StructureComputer):
    """收盘价距最近整数关口的百分比因子。"""

    template_id = "round_number_distance"
    outputs = ()
    uses_ohlc = False

    def __init__(self, step: float = 100.0) -> None:
        """初始化整数关口因子。

        Raises:
            ValueError: 步长非正。
        """
        if float(step) <= 0:
            raise ValueError("round_number_distance step 必须为正")
        self._step = float(step)
        super().__init__({"step": self._step}, "distance_pct")

    @property
    def required_bars(self) -> int:
        """只需当日收盘价。"""
        return 1

    def _evaluate(self, series: PriceSeries, t: int) -> dict[str, float | None] | None:
        """计算关口距离。"""
        value = round_number_distance_pct(series.closes[t], self._step)
        return None if value is None else {"distance_pct": value}

    def _spec_fields(self) -> tuple[str, str, str]:
        """返回元数据字段。"""
        step = f"{self._step:g}"
        return (
            f"round_number_distance_{step}",
            f"整数关口距离({step})",
            "收盘价相对最近整数关口（步长 step）的有符号百分比距离。",
        )


class TDSequentialComputer(_StructureComputer):
    """DeMark TD 序列（结构 9、完美化、TDST、计数 13）状态因子。"""

    template_id = "td_sequential"
    outputs = TD_OUTPUTS

    def __init__(self, window: int = 120, output: str = "setup_count") -> None:
        """初始化 TD 序列因子。

        Raises:
            ValueError: 窗口越界或 output 非法。
        """
        if int(window) < 40:
            raise ValueError("td_sequential window 不得小于 40")
        self._window = int(window)
        super().__init__({"window": self._window}, output)

    @property
    def required_bars(self) -> int:
        """回放窗口加翻转判定的前置根数。"""
        return td_required_bars(self._window)

    def _evaluate(self, series: PriceSeries, t: int) -> dict[str, float | None] | None:
        """回放窗口计算全部分量。"""
        return td_sequential(series, t, self._window)

    def _spec_fields(self) -> tuple[str, str, str]:
        """返回元数据字段。"""
        return (
            f"td_sequential_{self._window}_{self._output}",
            f"TD 序列({self._window}) {self._output}",
            "DeMark TD 序列：结构计数（9）、完美化、TDST 支撑阻力与计数（13）。",
        )


def structure_lookback(required_bars: Callable[[dict[str, Any]], int]) -> Callable[..., int]:
    """把“所需 K 线根数”函数包装为模板的回望自然日函数。

    Args:
        required_bars: 接收规范化参数、返回所需 K 线根数的函数。

    Returns:
        接收规范化参数、返回回望自然日数的函数。
    """

    def _lookback(params: Any) -> int:
        return period_lookback_days(required_bars(dict(params)))

    return _lookback
