"""跳空缺口因子：当日缺口与隔夜跳空、突破缺口、未回补缺口串、缺口支撑阻力、快速回补、岛形反转。

缺口识别与状态判定委托 ``domain/technical/gaps``。以 ``output`` 参数选择数值分量；同一上下文内
参数相同（不计 output）的实例共享一次逐日状态计算（``FactorContext.memo``），缺口列表按幅度
下限在上下文内只识别一次。只使用以目标日结尾的固定尾部窗口，实时短上下文与回测长上下文结果
一致。高低收缺失或非法的交易日整行剔除（与其他技术结构因子一致）；开盘价缺失只让当日
overnight_pct 不出值。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from typing import Any

from quant_etf_api.domain.technical.gaps import (
    GAP_OUTPUTS,
    Gap,
    GapParams,
    detect_gaps,
    gap_outputs,
)
from quant_etf_api.domain.technical.series import PriceSeries
from quant_etf_api.factors.base import (
    FactorContext,
    FactorSpec,
    FactorValue,
    index_on,
    period_lookback_days,
)

_VERSION = "1.0.0"
_DIGITS = 6


@dataclass(frozen=True)
class _GapSeries:
    """按指数缓存的已清洗序列。

    Attributes:
        dates: 升序交易日。
        series: 高低收序列；无合法数据时为 None。
        opens: 与 series 等长的开盘价，缺失或非法为 None。
    """

    dates: list[date]
    series: PriceSeries | None
    opens: list[float | None]


def _positive(value: Any) -> float | None:
    """把原始字段转为正的有限浮点数，否则返回 None。"""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number <= 0:
        return None
    return number


def _gap_series(index_code: str, ctx: FactorContext) -> _GapSeries:
    """取高低收齐全且合法的日线序列与对应开盘价（上下文内缓存）。"""

    def _build() -> _GapSeries:
        dates: list[date] = []
        highs: list[float] = []
        lows: list[float] = []
        closes: list[float] = []
        opens: list[float | None] = []
        for row_date, bar in zip(*ctx.bars_for(index_code)):
            h = _positive(getattr(bar, "high_price", None))
            lo = _positive(getattr(bar, "low_price", None))
            c = _positive(getattr(bar, "close_price", None))
            if h is None or lo is None or c is None or h < lo:
                continue
            dates.append(row_date)
            highs.append(h)
            lows.append(lo)
            closes.append(c)
            opens.append(_positive(getattr(bar, "open_price", None)))
        series = PriceSeries(highs, lows, closes) if dates else None
        return _GapSeries(dates, series, opens)

    return ctx.memo(("gap_series", index_code), _build)


class PriceGapComputer:
    """跳空缺口状态因子。"""

    template_id = "price_gap"
    outputs = GAP_OUTPUTS

    def __init__(
        self,
        window: int = 120,
        min_gap_pct: float = 0.0,
        breakout_window: int = 20,
        fill_window: int = 5,
        event_window: int = 5,
        island_max_bars: int = 10,
        output: str = "gap_pct",
    ) -> None:
        """初始化缺口因子。

        Raises:
            ValueError: 参数非法或 output 不在可选分量中。
        """
        if output not in self.outputs:
            raise ValueError(f"price_gap output 必须是 {list(self.outputs)} 之一")
        self._domain = GapParams(
            window=int(window),
            min_gap_pct=float(min_gap_pct),
            breakout_window=int(breakout_window),
            fill_window=int(fill_window),
            event_window=int(event_window),
            island_max_bars=int(island_max_bars),
        )
        self._params: dict[str, Any] = {
            "window": self._domain.window,
            "min_gap_pct": self._domain.min_gap_pct,
            "breakout_window": self._domain.breakout_window,
            "fill_window": self._domain.fill_window,
            "event_window": self._domain.event_window,
            "island_max_bars": self._domain.island_max_bars,
        }
        self._params_key = tuple(sorted(self._params.items()))
        self._output = output

    @property
    def spec(self) -> FactorSpec:
        """返回因子元数据。"""
        p = self._domain
        return FactorSpec(
            factor_id=(
                f"price_gap_{p.window}_{p.min_gap_pct:g}_{p.breakout_window}_{p.fill_window}_"
                f"{p.event_window}_{p.island_max_bars}_{self._output}"
            ),
            name=f"跳空缺口({p.window}/{p.min_gap_pct:g}%) {self._output}",
            category="technical",
            version=_VERSION,
            description=(
                "严格跳空缺口的当日幅度、隔夜跳空、突破缺口、未回补缺口串、缺口支撑阻力距离、"
                "快速回补与岛形反转状态。"
            ),
            required_data=["index_bars"],
            lookback_days=period_lookback_days(p.window),
        )

    def compute(self, index_code: str, trade_date: date, ctx: FactorContext) -> FactorValue:
        """计算单个交易日的因子值。"""
        return self.compute_batch(index_code, [trade_date], ctx)[trade_date]

    def compute_batch(
        self, index_code: str, dates: list[date], ctx: FactorContext
    ) -> dict[date, FactorValue]:
        """批量计算多个交易日的因子值。"""
        clean = _gap_series(index_code, ctx)
        states: dict[date, dict[str, float | None] | str] = ctx.memo(
            ("gap_state", index_code, self._params_key), dict
        )
        factor_id = self.spec.factor_id
        result: dict[date, FactorValue] = {}
        for trade_date in dates:
            state = states.get(trade_date)
            if state is None:
                state = self._state_for(index_code, clean, trade_date, ctx)
                states[trade_date] = state
            if isinstance(state, str):
                result[trade_date] = FactorValue(
                    factor_id=factor_id, numeric=None, payload={"reason": state}
                )
                continue
            value = state.get(self._output)
            payload: dict[str, Any] = {**self._params, "output": self._output}
            if value is None:
                payload["reason"] = "当前不存在对应缺口或开盘价缺失"
            result[trade_date] = FactorValue(
                factor_id=factor_id,
                numeric=None if value is None else round(float(value), _DIGITS),
                payload=payload,
            )
        return result

    def _state_for(
        self, index_code: str, clean: _GapSeries, trade_date: date, ctx: FactorContext
    ) -> dict[str, float | None] | str:
        """计算目标日全部分量，失败时返回缺失原因字符串。"""
        t = index_on(clean.dates, trade_date)
        if t is None or clean.series is None:
            return "当日高低收缺失"
        if t + 1 < self._domain.window:
            return f"高低收数据不足 {self._domain.window} 条"
        series = clean.series
        min_gap = self._domain.min_gap_pct
        gaps: list[Gap] = ctx.memo(
            ("gap_list", index_code, min_gap), lambda: detect_gaps(series, min_gap)
        )
        outputs = gap_outputs(series, clean.opens, gaps, t, self._domain)
        if outputs is None:
            return f"高低收数据不足 {self._domain.window} 条"
        return outputs
