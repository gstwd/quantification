"""量价类因子的纯计算口径（基于单指数日线）。

- 成交额波动（标准化）、量价相关：华西《行业有效量价因子与行业轮动》；
- 价量共振：华创《成交量的奥秘：另类价量共振指标》。

所有序列都在单个资产自身的交易日序列上计算，输入数据帧按日期升序、列名为
close / volume / amount，非正数由调用方置为缺失。
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class PvResonanceParam:
    """价量共振参数声明。

    Attributes:
        name: 参数名。
        default: 研报默认值。
        minimum: 最小值（含）。
        maximum: 最大值（含）。
        integer: 是否为整数参数。
    """

    name: str
    default: float
    minimum: float
    maximum: float
    integer: bool = True


# 价量共振参数：默认值取研报口径，范围与因子模板 parameter_schema 一致（由测试守护）
PV_RESONANCE_PARAMS: tuple[PvResonanceParam, ...] = (
    PvResonanceParam("bma_window", 50, 5, 200),
    PvResonanceParam("ama_window", 100, 10, 250),
    PvResonanceParam("lag", 3, 1, 20),
    PvResonanceParam("fast_window", 5, 2, 60),
    PvResonanceParam("slow_window", 90, 20, 250),
    PvResonanceParam("bull_threshold", 1.125, 0.5, 2.0, integer=False),
    PvResonanceParam("bear_threshold", 1.275, 0.5, 2.0, integer=False),
)


def resolve_pv_resonance_params(raw: Mapping[str, Any] | None) -> dict[str, float]:
    """补齐价量共振参数默认值并校验类型与范围。

    Args:
        raw: 传入参数，可为 None。

    Returns:
        已解析参数（整数参数转为 int）。

    Raises:
        ValueError: 出现未声明参数、类型非法或越界。
    """
    raw = dict(raw or {})
    unknown = sorted(set(raw) - {p.name for p in PV_RESONANCE_PARAMS})
    if unknown:
        raise ValueError(f"价量共振不支持参数：{', '.join(unknown)}")
    resolved: dict[str, float] = {}
    for spec in PV_RESONANCE_PARAMS:
        value = raw.get(spec.name, spec.default)
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"价量共振参数 {spec.name} 必须为数字") from exc
        if spec.integer:
            if not number.is_integer():
                raise ValueError(f"价量共振参数 {spec.name} 必须为整数")
            number = int(number)
        if number < spec.minimum or number > spec.maximum:
            raise ValueError(f"价量共振参数 {spec.name} 超出范围 [{spec.minimum}, {spec.maximum}]")
        resolved[spec.name] = number
    return resolved


def weighted_moving_average(values: pd.Series, window: int) -> pd.Series:
    """线性加权移动平均（权重 1..window，与 talib.WMA 一致），窗口内含 NaN 时为 NaN。

    Args:
        values: 输入序列。
        window: 窗口长度（>= 1）。

    Returns:
        与输入同索引的 WMA 序列。
    """
    window = max(int(window), 1)
    arr = values.to_numpy(dtype=float)
    out = np.full(arr.shape, np.nan)
    if len(arr) >= window:
        weights = np.arange(1, window + 1, dtype=float)
        conv = np.convolve(arr, weights[::-1], mode="valid") / weights.sum()
        out[window - 1 :] = conv
    return pd.Series(out, index=values.index)


def hull_moving_average(values: pd.Series, window: int) -> pd.Series:
    """Hull 均线：WMA(2·WMA(x, n/2) − WMA(x, n), √n)。"""
    half = weighted_moving_average(values, int(window * 0.5))
    full = weighted_moving_average(values, window)
    return weighted_moving_average(2 * half - full, int(math.sqrt(window)))


def amount_volatility(df: pd.DataFrame, window: int) -> pd.Series:
    """成交额波动（标准化）：−Std(amount, d) / Mean(amount, d)。

    成交额变异系数取负，成交稳定的指数取值高；除以均值使跨指数量级可比。
    """
    amount = df["amount"]
    return -(amount.rolling(window).std() / amount.rolling(window).mean())


def price_volume_corr(df: pd.DataFrame, window: int) -> pd.Series:
    """量价相关：−Corr(close, volume, d)，量价背离时取值高。"""
    return -df["close"].rolling(window).corr(df["volume"])


def pv_resonance(df: pd.DataFrame, p: Mapping[str, float]) -> pd.DataFrame:
    """华创价量共振：value = price_mom × vol_mom，on = value > 分市场阈值。

    price_mom = HMA(C, bma) / HMA(C, bma).shift(lag)；
    vol_mom = HMA(V, 5) / HMA(V, ama)；
    MA(C, fast) > MA(C, slow) 为多头市场，阈值取 bull_threshold，否则 bear_threshold。

    Args:
        df: 含 close / volume 列的日线（按日期升序）。
        p: 已解析参数（见 ``resolve_pv_resonance_params``）。

    Returns:
        与 df 同索引、列 value / threshold / price_mom / vol_mom / on 的数据帧。
    """
    sub = df[["close", "volume"]].dropna()
    bma_line = hull_moving_average(sub["close"], int(p["bma_window"]))
    price_mom = bma_line / bma_line.shift(int(p["lag"]))
    vol_mom = hull_moving_average(sub["volume"], 5) / hull_moving_average(
        sub["volume"], int(p["ama_window"])
    )
    value = price_mom * vol_mom
    fast = sub["close"].rolling(int(p["fast_window"])).mean()
    slow = sub["close"].rolling(int(p["slow_window"])).mean()
    threshold = pd.Series(
        np.where(fast > slow, p["bull_threshold"], p["bear_threshold"]), index=sub.index
    ).where(slow.notna())
    out = pd.DataFrame(
        {"value": value, "threshold": threshold, "price_mom": price_mom, "vol_mom": vol_mom}
    )
    valid = value.notna() & threshold.notna()
    out["on"] = (value > threshold).astype(float).where(valid)
    return out.reindex(df.index)
