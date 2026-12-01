"""趋势与横盘环境强度、整数心理关口距离。"""

from __future__ import annotations

import math
from collections.abc import Sequence

REGIME_OUTPUTS = ("trend_strength", "range_strength")

# EMA 平滑的预热倍数：固定截取 period + 倍数×平滑周期 根收盘价，
# 使实时与长历史上下文从相同的起点递推，结果一致
_EMA_WARMUP_MULTIPLE = 4


def regime_required_bars(period: int, smooth_period: int) -> int:
    """返回计算趋势环境所需的收盘价根数。

    Args:
        period: 回望窗口（交易日）。
        smooth_period: EMA 平滑周期，1 表示不平滑。

    Returns:
        所需收盘价根数。
    """
    warmup = _EMA_WARMUP_MULTIPLE * smooth_period if smooth_period > 1 else 0
    return period + 1 + warmup


def _ema(values: Sequence[float], period: int) -> list[float]:
    """从首值起递推的 EMA。"""
    alpha = 2.0 / (period + 1.0)
    out = [values[0]]
    for value in values[1:]:
        out.append(alpha * value + (1.0 - alpha) * out[-1])
    return out


def trend_regime(
    closes: Sequence[float], t: int, period: int, smooth_period: int
) -> dict[str, float] | None:
    """计算目标日 t 的趋势强度与横盘强度。

    - trend_strength：带符号效率比，即 period 日对数净变动除以逐日对数变动绝对值之和，
      取值 -1~1，绝对值越大趋势越干净，符号表示方向；路径长度为 0 时记 0。
    - range_strength：1 - R²，R² 为对数价格对时间做 OLS 的拟合优度，越接近 1 越像横盘；
      价格完全不变时记 1。

    Args:
        closes: 按日期升序的正收盘价序列。
        t: 目标日下标。
        period: 回望窗口（交易日），不小于 2。
        smooth_period: EMA 平滑周期，1 表示不平滑。

    Returns:
        {"trend_strength": ..., "range_strength": ...}；数据不足时返回 None。

    Raises:
        ValueError: 参数越界或价格非正。
    """
    if period < 2 or smooth_period < 1:
        raise ValueError("趋势环境参数越界")
    need = regime_required_bars(period, smooth_period)
    if t + 1 < need:
        return None
    raw = closes[t - need + 1 : t + 1]
    if any(v <= 0 or not math.isfinite(v) for v in raw):
        raise ValueError("收盘价必须为正的有限数")
    smoothed = _ema(raw, smooth_period) if smooth_period > 1 else list(raw)
    logs = [math.log(v) for v in smoothed[-(period + 1) :]]
    net = logs[-1] - logs[0]
    path = sum(abs(logs[i] - logs[i - 1]) for i in range(1, len(logs)))
    trend = net / path if path > 0 else 0.0
    n = len(logs)
    mean_x = (n - 1) / 2.0
    mean_y = sum(logs) / n
    sxx = sum((i - mean_x) ** 2 for i in range(n))
    syy = sum((y - mean_y) ** 2 for y in logs)
    sxy = sum((i - mean_x) * (y - mean_y) for i, y in enumerate(logs))
    r2 = (sxy * sxy) / (sxx * syy) if syy > 0 else 0.0
    return {"trend_strength": trend, "range_strength": 1.0 - r2}


def round_number_distance_pct(close: float, step: float) -> float | None:
    """返回收盘价相对最近整数关口的有符号百分比距离。

    Args:
        close: 收盘价。
        step: 关口步长（如 100 点）。

    Returns:
        (close / 最近关口 - 1) × 100；最近关口为 0 时返回 None。

    Raises:
        ValueError: 步长非正。
    """
    if step <= 0:
        raise ValueError("关口步长必须为正")
    nearest = math.floor(close / step + 0.5) * step
    if nearest <= 0:
        return None
    return (close / nearest - 1.0) * 100.0
