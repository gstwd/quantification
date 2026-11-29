"""个人市场预测的周期定义、经验权重约束与连续判断规则。"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

ForecastHorizon = Literal["next_day", "next_week", "next_month", "next_year"]
ForecastDirection = Literal["bullish", "neutral", "bearish"]
RevisionAction = Literal["initiated", "continued", "adjusted", "invalidated"]

HORIZON_DAYS: dict[str, int] = {
    "next_day": 1,
    "next_week": 5,
    "next_month": 20,
    "next_year": 252,
}

HORIZON_REVIEW_LOOKBACKS: dict[str, int] = {
    "next_day": 5,
    "next_week": 20,
    "next_month": 120,
    "next_year": 756,
}

HORIZON_LABELS: dict[str, str] = {
    "next_day": "下一交易日",
    "next_week": "未来一周",
    "next_month": "未来一个月",
    "next_year": "未来一年",
}

MAX_EXPERIENCE_ADJUSTMENT_BY_MATURITY: dict[str, float] = {
    "observing": 0.0,
    "candidate": 5.0,
    "validated": 10.0,
}
MAX_TOTAL_EXPERIENCE_ADJUSTMENT = 20.0


@dataclass(frozen=True)
class ExperienceAdjustment:
    """经验卡对单个预测周期的影响。"""

    experience_id: str
    maturity: str
    triggered: bool
    horizon_matches: bool
    adjustment_pct: float
    applicable: bool = True


@dataclass(frozen=True)
class ForecastOutcomeMetrics:
    """预测到期的确定性结果。"""

    result_status: str
    actual_return_pct: float | None
    max_return_pct: float | None
    min_return_pct: float | None
    max_drawdown_pct: float | None
    relative_return_pct: float | None
    direction_hit: bool | None
    range_hit: bool | None
    brier_score: float | None


def validate_horizon(horizon: str) -> str:
    """校验预测周期。

    Args:
        horizon: 周期代码。

    Returns:
        原样返回合法代码。

    Raises:
        ValueError: 周期未知。
    """
    if horizon not in HORIZON_DAYS:
        raise ValueError(f"未知预测周期：{horizon}")
    return horizon


def validate_revision_action(action: str) -> str:
    """校验判断链动作。

    Args:
        action: initiated / continued / adjusted / invalidated。

    Returns:
        原样返回合法动作。

    Raises:
        ValueError: 动作未知。
    """
    if action not in {"initiated", "continued", "adjusted", "invalidated"}:
        raise ValueError(f"未知判断链动作：{action}")
    return action


def validate_horizon_scenarios(probabilities: list[float]) -> None:
    """校验每个周期的互斥情景概率。

    Args:
        probabilities: 各情景概率（百分比）。

    Raises:
        ValueError: 概率为空、越界或合计不为100%。
    """
    if not probabilities:
        raise ValueError("每个预测周期至少需要一个情景")
    if any(value < 0 or value > 100 for value in probabilities):
        raise ValueError("情景概率必须位于0到100之间")
    if not math.isclose(sum(probabilities), 100.0, abs_tol=0.01):
        raise ValueError("同一周期的情景概率必须合计100%")


def validate_experience_adjustments(adjustments: list[ExperienceAdjustment]) -> float:
    """校验经验影响并返回净调整值。

    Args:
        adjustments: 同一周期内的全部经验调整。

    Returns:
        净调整百分点。

    Raises:
        ValueError: 观察中经验被使用、周期/触发不满足或单卡/总调整越界。
    """
    total = 0.0
    for item in adjustments:
        cap = MAX_EXPERIENCE_ADJUSTMENT_BY_MATURITY.get(item.maturity)
        if cap is None:
            raise ValueError(f"未知经验成熟度：{item.maturity}")
        if item.maturity == "observing" and not math.isclose(item.adjustment_pct, 0.0):
            raise ValueError(f"观察中经验 {item.experience_id} 的权重必须为0")
        if item.adjustment_pct and (
            not item.applicable or not item.triggered or not item.horizon_matches
        ):
            raise ValueError(f"经验 {item.experience_id} 未触发或不适用于当前周期")
        if abs(item.adjustment_pct) > cap + 1e-9:
            raise ValueError(
                f"经验 {item.experience_id} 调整 {item.adjustment_pct:+.1f}pp "
                f"超过 {item.maturity} 上限 {cap:.1f}pp"
            )
        total += item.adjustment_pct
    if abs(total) > MAX_TOTAL_EXPERIENCE_ADJUSTMENT + 1e-9:
        raise ValueError(
            f"经验净调整 {total:+.1f}pp 超过总上限 "
            f"±{MAX_TOTAL_EXPERIENCE_ADJUSTMENT:.1f}pp"
        )
    return round(total, 2)


def clamp_probability(value: float) -> float:
    """把方向概率限制在0到100之间。"""
    return round(max(0.0, min(100.0, value)), 2)


def return_metrics(
    closes: list[float],
    *,
    start_index: int,
    horizon_days: int,
    benchmark_closes: list[float] | None = None,
) -> dict[str, float | None]:
    """计算预测周期内的收益与风险指标。

    Args:
        closes: 标的收盘价序列。
        start_index: 预测基准日索引。
        horizon_days: 结果交易日数。
        benchmark_closes: 可选基准收盘价序列，需与 closes 日期轴一致。

    Returns:
        包含期末收益、最大/最小收益、最大回撤和相对收益的字典。
    """
    end_index = start_index + horizon_days
    if start_index < 0 or end_index >= len(closes):
        return {
            "end_return_pct": None,
            "max_return_pct": None,
            "min_return_pct": None,
            "max_drawdown_pct": None,
            "relative_return_pct": None,
        }
    base = float(closes[start_index])
    if base <= 0:
        return {
            "end_return_pct": None,
            "max_return_pct": None,
            "min_return_pct": None,
            "max_drawdown_pct": None,
            "relative_return_pct": None,
        }
    future = [float(item) for item in closes[start_index + 1 : end_index + 1]]
    returns = [(item / base - 1.0) * 100.0 for item in future]
    running_peak = 100.0
    max_drawdown = 0.0
    for item in future:
        relative = item / base * 100.0
        running_peak = max(running_peak, relative)
        max_drawdown = min(max_drawdown, (relative / running_peak - 1.0) * 100.0)
    relative_return = None
    if benchmark_closes is not None and len(benchmark_closes) == len(closes):
        benchmark_base = float(benchmark_closes[start_index])
        benchmark_end = float(benchmark_closes[end_index])
        if benchmark_base > 0:
            benchmark_return = (benchmark_end / benchmark_base - 1.0) * 100.0
            relative_return = returns[-1] - benchmark_return
    return {
        "end_return_pct": round(returns[-1], 4),
        "max_return_pct": round(max(returns), 4),
        "min_return_pct": round(min(returns), 4),
        "max_drawdown_pct": round(max_drawdown, 4),
        "relative_return_pct": (
            None if relative_return is None else round(relative_return, 4)
        ),
    }


def resolve_forecast_outcome(
    *,
    direction: str,
    direction_probability_pct: float,
    expected_return_low_pct: float | None,
    expected_return_high_pct: float | None,
    metrics: dict[str, float | None],
    invalidated: bool,
) -> ForecastOutcomeMetrics:
    """根据确定性市场指标结算一个周期预测。

    Args:
        direction: bullish / neutral / bearish。
        direction_probability_pct: 预测方向概率。
        expected_return_low_pct: 预期期末收益下限。
        expected_return_high_pct: 预期期末收益上限。
        metrics: ``return_metrics`` 输出。
        invalidated: 是否在到期前触发推翻条件。

    Returns:
        预测结果指标。
    """
    actual = metrics.get("end_return_pct")
    if invalidated:
        result_status = "invalidated"
    elif actual is None:
        result_status = "unscorable"
    elif direction == "bullish":
        result_status = "hit" if actual > 0 else "miss"
    elif direction == "bearish":
        result_status = "hit" if actual < 0 else "miss"
    else:
        result_status = "hit" if abs(actual) <= 1.0 else "miss"
    direction_hit = None if actual is None else result_status == "hit"
    range_hit = None
    if (
        actual is not None
        and expected_return_low_pct is not None
        and expected_return_high_pct is not None
    ):
        range_hit = expected_return_low_pct <= actual <= expected_return_high_pct
    brier = None
    if actual is not None:
        probability = direction_probability_pct / 100.0
        observed = 1.0 if (direction == "bullish" and actual > 0) else 0.0
        if direction == "bearish":
            observed = 1.0 if actual < 0 else 0.0
        if direction == "neutral":
            observed = 1.0 if abs(actual) <= 1.0 else 0.0
        brier = round((probability - observed) ** 2, 6)
    return ForecastOutcomeMetrics(
        result_status=result_status,
        actual_return_pct=actual,
        max_return_pct=metrics.get("max_return_pct"),
        min_return_pct=metrics.get("min_return_pct"),
        max_drawdown_pct=metrics.get("max_drawdown_pct"),
        relative_return_pct=metrics.get("relative_return_pct"),
        direction_hit=direction_hit,
        range_hit=range_hit,
        brier_score=brier,
    )


def next_revision_action(
    *,
    has_previous: bool,
    invalidated: bool,
    thesis_changed: bool,
) -> RevisionAction:
    """推导当前判断相对前一条链的动作。

    Args:
        has_previous: 是否存在上一周期判断。
        invalidated: 上一判断是否被明确推翻。
        thesis_changed: 当前主结论是否改变。

    Returns:
        判断链动作。
    """
    if not has_previous or invalidated:
        return "initiated"
    return "adjusted" if thesis_changed else "continued"
