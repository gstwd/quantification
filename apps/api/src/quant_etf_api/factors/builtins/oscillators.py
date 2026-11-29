"""MACD 与 KDJ 振荡指标因子。"""

from __future__ import annotations

import bisect
from datetime import date

from quant_etf_api.factors.base import (
    FactorContext,
    FactorSpec,
    FactorValue,
    period_lookback_days,
)

_KDJ_FIELDS = ("high_price", "low_price", "close_price")


def _ema(values: list[float], period: int) -> list[float | None]:
    """计算从首值开始递推的 EMA。

    Args:
        values: 按日期升序的数值序列。
        period: EMA 周期。

    Returns:
        与输入等长的 EMA 序列；前 period-1 个值为空。
    """
    if len(values) < period:
        return [None] * len(values)
    alpha = 2.0 / (period + 1.0)
    seed = sum(values[:period]) / period
    result: list[float | None] = [None] * (period - 1)
    result.append(seed)
    current = seed
    for value in values[period:]:
        current = alpha * value + (1.0 - alpha) * current
        result.append(current)
    return result


class MACDComputer:
    """MACD 因子计算器，可选择 DIF、DEA 或柱体。"""

    def __init__(
        self,
        fast_period: int = 12,
        slow_period: int = 26,
        signal_period: int = 9,
        output: str = "hist",
    ) -> None:
        """初始化 MACD。

        Args:
            fast_period: 快线 EMA 周期。
            slow_period: 慢线 EMA 周期。
            signal_period: DEA 平滑周期。
            output: dif / dea / hist。

        Raises:
            ValueError: 参数非法或周期顺序错误。
        """
        if fast_period < 2 or slow_period <= fast_period or signal_period < 2:
            raise ValueError("MACD 周期必须满足 2 <= fast < slow 且 signal >= 2")
        if output not in {"dif", "dea", "hist"}:
            raise ValueError("MACD output 必须是 dif / dea / hist")
        self._fast = int(fast_period)
        self._slow = int(slow_period)
        self._signal = int(signal_period)
        self._output = output
        # 固定截取足够长的尾部窗口，使实时和长历史上下文从相同 EMA 种子开始。
        self._warmup = max(40, self._slow + self._signal * 3)

    @property
    def spec(self) -> FactorSpec:
        """返回 MACD 的因子元数据。"""
        return FactorSpec(
            factor_id=f"macd_{self._fast}_{self._slow}_{self._signal}_{self._output}",
            name=f"MACD({self._fast},{self._slow},{self._signal}) {self._output}",
            category="technical",
            version="1.0.0",
            description="指数收盘价的 MACD DIF、DEA 或两倍柱体。",
            required_data=["index_bars"],
            lookback_days=period_lookback_days(self._warmup),
        )

    def compute(self, index_code: str, trade_date: date, ctx: FactorContext) -> FactorValue:
        """计算单个交易日的 MACD 分量。"""
        return self.compute_batch(index_code, [trade_date], ctx)[trade_date]

    def compute_batch(
        self,
        index_code: str,
        dates: list[date],
        ctx: FactorContext,
    ) -> dict[date, FactorValue]:
        """批量计算 MACD 分量。"""
        close_dates, closes = ctx.closes(index_code)
        result: dict[date, FactorValue] = {}
        for trade_date in dates:
            idx = bisect.bisect_right(close_dates, trade_date) - 1
            if idx < 0 or close_dates[idx] != trade_date or idx + 1 < self._warmup:
                result[trade_date] = FactorValue(
                    factor_id=self.spec.factor_id,
                    numeric=None,
                    payload={"reason": f"收盘价不足 {self._warmup} 条"},
                )
                continue
            window = closes[idx - self._warmup + 1 : idx + 1]
            fast = _ema(window, self._fast)
            slow = _ema(window, self._slow)
            dif_values: list[float] = []
            dif_start = self._slow - 1
            for i in range(dif_start, len(window)):
                fast_value = fast[i]
                slow_value = slow[i]
                if fast_value is None or slow_value is None:
                    continue
                dif_values.append(fast_value - slow_value)
            dea = _ema(dif_values, self._signal)
            if not dea or dea[-1] is None:
                value = None
            else:
                dif = dif_values[-1]
                dea_value = float(dea[-1])
                value = {"dif": dif, "dea": dea_value, "hist": 2.0 * (dif - dea_value)}[
                    self._output
                ]
            result[trade_date] = FactorValue(
                factor_id=self.spec.factor_id,
                numeric=None if value is None else round(float(value), 4),
                payload={
                    "fast": self._fast,
                    "slow": self._slow,
                    "signal": self._signal,
                    "output": self._output,
                },
            )
        return result


class KDJComputer:
    """KDJ 因子计算器，可选择 K、D 或 J。"""

    def __init__(
        self,
        period: int = 9,
        k_smooth: int = 3,
        d_smooth: int = 3,
        output: str = "j",
    ) -> None:
        """初始化 KDJ。

        Args:
            period: RSV 高低点窗口。
            k_smooth: K 平滑周期。
            d_smooth: D 平滑周期。
            output: k / d / j。

        Raises:
            ValueError: 参数非法。
        """
        if period < 2 or k_smooth < 2 or d_smooth < 2:
            raise ValueError("KDJ 周期参数必须不小于 2")
        if output not in {"k", "d", "j"}:
            raise ValueError("KDJ output 必须是 k / d / j")
        self._period = int(period)
        self._k_smooth = int(k_smooth)
        self._d_smooth = int(d_smooth)
        self._output = output
        self._warmup = self._period + self._k_smooth + self._d_smooth + 5

    @property
    def spec(self) -> FactorSpec:
        """返回 KDJ 的因子元数据。"""
        return FactorSpec(
            factor_id=(
                f"kdj_{self._period}_{self._k_smooth}_{self._d_smooth}_{self._output}"
            ),
            name=f"KDJ({self._period},{self._k_smooth},{self._d_smooth}) {self._output}",
            category="technical",
            version="1.0.0",
            description="指数 RSV 经 K/D 简单平滑后的 K、D、J 分量。",
            required_data=["index_bars"],
            lookback_days=period_lookback_days(self._warmup),
            native_0_100=False,
        )

    def compute(self, index_code: str, trade_date: date, ctx: FactorContext) -> FactorValue:
        """计算单个交易日的 KDJ 分量。"""
        return self.compute_batch(index_code, [trade_date], ctx)[trade_date]

    def compute_batch(
        self,
        index_code: str,
        dates: list[date],
        ctx: FactorContext,
    ) -> dict[date, FactorValue]:
        """批量计算 KDJ 分量。"""
        series_dates, bars = ctx.series(index_code, _KDJ_FIELDS)
        result: dict[date, FactorValue] = {}
        for trade_date in dates:
            idx = bisect.bisect_right(series_dates, trade_date) - 1
            if idx < 0 or series_dates[idx] != trade_date or idx + 1 < self._warmup:
                result[trade_date] = FactorValue(
                    factor_id=self.spec.factor_id,
                    numeric=None,
                    payload={"reason": f"OHLC 数据不足 {self._warmup} 条"},
                )
                continue
            window = bars[idx - self._warmup + 1 : idx + 1]
            rsv_values: list[float] = []
            for i in range(self._period - 1, len(window)):
                high = max(item[0] for item in window[i - self._period + 1 : i + 1])
                low = min(item[1] for item in window[i - self._period + 1 : i + 1])
                close = window[i][2]
                rsv = 50.0 if high <= low else (close - low) / (high - low) * 100.0
                rsv_values.append(rsv)
            if len(rsv_values) < self._k_smooth + self._d_smooth:
                value = None
            else:
                k_values = [
                    sum(rsv_values[i - self._k_smooth + 1 : i + 1]) / self._k_smooth
                    for i in range(self._k_smooth - 1, len(rsv_values))
                ]
                if len(k_values) < self._d_smooth:
                    value = None
                else:
                    d_values = [
                        sum(k_values[i - self._d_smooth + 1 : i + 1]) / self._d_smooth
                        for i in range(self._d_smooth - 1, len(k_values))
                    ]
                    k = k_values[-1]
                    d = d_values[-1]
                    value = {"k": k, "d": d, "j": 3.0 * k - 2.0 * d}[self._output]
            result[trade_date] = FactorValue(
                factor_id=self.spec.factor_id,
                numeric=None if value is None else round(float(value), 4),
                payload={
                    "period": self._period,
                    "k_smooth": self._k_smooth,
                    "d_smooth": self._d_smooth,
                    "output": self._output,
                },
            )
        return result
