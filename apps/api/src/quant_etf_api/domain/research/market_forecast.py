"""个人市场预测的周期定义、经验权重约束与连续判断规则。"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from quant_etf_api.domain.research.market_experience import (
    ComparisonOperator,
    compare,
    wilson_interval,
)
from quant_etf_api.domain.technical.series import PriceSeries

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

RESOLUTION_CALIBER = "forecast_resolution_v2"
"""结算口径版本；存量结算的 ``metrics_json`` 不带该键，按 ``forecast_resolution_v1`` 解释。"""

LEGACY_RESOLUTION_CALIBER = "forecast_resolution_v1"

PATH_RESOLUTION_CALIBER = "scenario_path_v1"
"""情景路径预测（``market_forecast_v2``）的结算口径：方向与规则沿用 v2 判定，另记路径误差。"""

PATH_FORECAST_HORIZON = "next_month"
"""情景路径预测在周期表中使用的周期键，经验卡按该周期的结果定义结算。"""

PATH_FORECAST_DAYS = 20
"""情景路径预测覆盖的未来交易日数。"""

PATH_FIRST_POINT_MAX_GAP_PCT = 6.0
"""情景路径首日点位相对基准日收盘的最大偏离（%），防止路径与当前价格脱节。"""

NEUTRAL_BAND_PCT: dict[str, float] = {
    "next_day": 0.4,
    "next_week": 1.0,
    "next_month": 2.0,
    "next_year": 8.0,
}
"""各周期期末收益落在 ±带宽内视为中性；带宽随周期变长而放宽。

沪深300 2016 年以来日、周、月、年分别约 35%、34%、34%、23% 的样本落在带内，
中性不成为多数结果，方向判断才有区分度。
"""

DATA_GRACE_TRADE_DAYS = 10
"""周期到期后行情仍缺失，超过该交易日数即记为 unscorable，否则继续等待。"""

CALIBRATION_BUCKETS: tuple[tuple[float, float], ...] = (
    (0.0, 50.0),
    (50.0, 60.0),
    (60.0, 70.0),
    (70.0, 80.0),
    (80.0, 100.01),
)

RulesHit = Literal["all", "partial", "none"]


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
class ResolutionRule:
    """一条确定性结算规则。"""

    metric: str
    operator: ComparisonOperator
    threshold: float
    benchmark_index_code: str | None = None


@dataclass(frozen=True)
class RuleResult:
    """结算规则的判定结果；``passed`` 为 None 表示所需数据缺失。"""

    metric: str
    operator: str
    threshold: float
    benchmark_index_code: str | None
    value: float | None
    passed: bool | None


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
    realized_direction: ForecastDirection | None = None
    rules_hit: RulesHit | None = None
    rule_results: list[RuleResult] = field(default_factory=list)
    base_brier_score: float | None = None
    multiclass_brier_score: float | None = None
    climatology_brier_score: float | None = None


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


def realized_direction(actual_return_pct: float, horizon_key: str) -> ForecastDirection:
    """按周期中性带把期末收益映射为实际方向。

    Args:
        actual_return_pct: 期末收益（%）。
        horizon_key: 预测周期。

    Returns:
        bullish / neutral / bearish。
    """
    band = NEUTRAL_BAND_PCT[validate_horizon(horizon_key)]
    if actual_return_pct > band:
        return "bullish"
    if actual_return_pct < -band:
        return "bearish"
    return "neutral"


def evaluate_resolution_rules(
    rules: Sequence[ResolutionRule],
    metrics: Mapping[str, float | None],
    relative_by_benchmark: Mapping[str, float | None],
    default_benchmark: str | None,
) -> list[RuleResult]:
    """逐条判定结算规则。

    Args:
        rules: 预测周期写明的结算规则。
        metrics: ``return_metrics`` 输出（不含相对收益）。
        relative_by_benchmark: 基准代码 → 相对该基准的期末超额收益。
        default_benchmark: 规则未写基准时使用的周期基准。

    Returns:
        与 ``rules`` 顺序一致的判定结果。
    """
    results: list[RuleResult] = []
    for rule in rules:
        benchmark = rule.benchmark_index_code or default_benchmark
        if rule.metric == "relative_return_pct":
            value = relative_by_benchmark.get(benchmark) if benchmark else None
        else:
            value = metrics.get(rule.metric)
        passed = None if value is None else compare(value, rule.operator, rule.threshold)
        results.append(
            RuleResult(
                metric=rule.metric,
                operator=rule.operator,
                threshold=rule.threshold,
                benchmark_index_code=benchmark if rule.metric == "relative_return_pct" else None,
                value=None if value is None else round(value, 4),
                passed=passed,
            )
        )
    return results


def _rules_hit(results: Sequence[RuleResult]) -> RulesHit | None:
    """汇总规则命中程度；全部缺数据时返回 None。"""
    decided = [item.passed for item in results if item.passed is not None]
    if not decided:
        return None
    if all(decided):
        return "all"
    return "partial" if any(decided) else "none"


def _binary_brier(probability_pct: float | None, observed: bool) -> float | None:
    """单一事件概率的 Brier 分数。"""
    if probability_pct is None:
        return None
    return round((probability_pct / 100.0 - (1.0 if observed else 0.0)) ** 2, 6)


def scenario_distribution(
    scenarios: Iterable[tuple[str, float]],
) -> dict[str, float] | None:
    """把互斥情景按方向汇总成三分类概率（0~1）。

    Args:
        scenarios: (方向, 概率百分比) 序列。

    Returns:
        bullish/neutral/bearish 概率；总和为 0 时返回 None。
    """
    totals = {"bullish": 0.0, "neutral": 0.0, "bearish": 0.0}
    for direction, probability in scenarios:
        if direction in totals:
            totals[direction] += probability
    total = sum(totals.values())
    if total <= 0:
        return None
    return {key: value / total for key, value in totals.items()}


def multiclass_brier(
    distribution: Mapping[str, float] | None,
    realized: str,
    keys: Sequence[str] = ("bullish", "neutral", "bearish"),
) -> float | None:
    """三分类 Brier 分数（0 最好，2 最差）。

    Args:
        distribution: 各类别概率（0~1）。
        realized: 实际类别。
        keys: 类别键，缺省为方向三分类。

    Returns:
        Brier 分数；没有分布时返回 None。
    """
    if distribution is None:
        return None
    return round(
        sum(
            (distribution.get(key, 0.0) - (1.0 if key == realized else 0.0)) ** 2
            for key in keys
        ),
        6,
    )


def resolve_forecast_outcome(
    *,
    horizon_key: str,
    direction: str,
    direction_probability_pct: float,
    base_probability_pct: float | None,
    expected_return_low_pct: float | None,
    expected_return_high_pct: float | None,
    metrics: Mapping[str, float | None],
    rule_results: Sequence[RuleResult],
    scenarios: Iterable[tuple[str, float]],
    reference_probability_pct: float | None,
    invalidated: bool,
) -> ForecastOutcomeMetrics:
    """按 ``forecast_resolution_v2`` 口径结算一个周期预测。

    方向按周期中性带判定；结算规则逐条判定。方向与规则都命中记 hit，只中其一记 partial，
    都未命中记 miss。被推翻的周期状态记 invalidated，但指标和分数照常计算，避免推翻成为回避计分的出口。

    Args:
        horizon_key: 预测周期。
        direction: 预测方向。
        direction_probability_pct: 含经验调整的最终方向概率。
        base_probability_pct: 经验调整前的技术基础概率。
        expected_return_low_pct: 预期期末收益下限。
        expected_return_high_pct: 预期期末收益上限。
        metrics: ``return_metrics`` 输出。
        rule_results: ``evaluate_resolution_rules`` 输出。
        scenarios: (方向, 概率百分比) 情景序列。
        reference_probability_pct: 历史基率给出的同方向概率，缺失时不计算基率 Brier。
        invalidated: 到期前是否已触发结构化推翻条件。

    Returns:
        预测结果指标。
    """
    actual = metrics.get("end_return_pct")
    rules_hit = _rules_hit(rule_results)
    common = {
        "actual_return_pct": actual,
        "max_return_pct": metrics.get("max_return_pct"),
        "min_return_pct": metrics.get("min_return_pct"),
        "max_drawdown_pct": metrics.get("max_drawdown_pct"),
        "relative_return_pct": metrics.get("relative_return_pct"),
        "rules_hit": rules_hit,
        "rule_results": list(rule_results),
    }
    if actual is None:
        return ForecastOutcomeMetrics(
            result_status="unscorable",
            direction_hit=None,
            range_hit=None,
            brier_score=None,
            **common,
        )
    realized = realized_direction(actual, horizon_key)
    direction_hit = realized == direction
    range_hit = None
    if expected_return_low_pct is not None and expected_return_high_pct is not None:
        range_hit = expected_return_low_pct <= actual <= expected_return_high_pct
    if invalidated:
        result_status = "invalidated"
    else:
        score = int(direction_hit) + int(rules_hit == "all") if rules_hit else None
        if score is None:
            result_status = "hit" if direction_hit else "miss"
        else:
            result_status = {2: "hit", 1: "partial", 0: "miss"}[score]
    return ForecastOutcomeMetrics(
        result_status=result_status,
        direction_hit=direction_hit,
        range_hit=range_hit,
        brier_score=_binary_brier(direction_probability_pct, direction_hit),
        realized_direction=realized,
        base_brier_score=_binary_brier(base_probability_pct, direction_hit),
        multiclass_brier_score=multiclass_brier(scenario_distribution(scenarios), realized),
        climatology_brier_score=_binary_brier(reference_probability_pct, direction_hit),
        **common,
    )


def score_scenario_paths(
    actual_closes: Sequence[float],
    scenarios: Iterable[tuple[str, float, Sequence[float]]],
) -> dict[str, object] | None:
    """计算各情景模拟路径与实际收盘的平均绝对百分比误差（MAPE）。

    Args:
        actual_closes: 周期内逐日实际收盘（不含基准日），与路径点位一一对应。
        scenarios: (情景键, 概率百分比, 逐日路径收盘) 序列。

    Returns:
        ``scenario_mape``（情景键 → MAPE%）、``closest_scenario``、
        ``closest_probability_pct`` 与 ``probability_weighted_mape``；无可比路径时返回 None。
    """
    if not actual_closes:
        return None
    mape: dict[str, float] = {}
    probabilities: dict[str, float] = {}
    for key, probability, path in scenarios:
        if len(path) != len(actual_closes):
            continue
        errors = [
            abs(predicted / actual - 1.0) * 100.0
            for predicted, actual in zip(path, actual_closes)
            if actual
        ]
        if not errors:
            continue
        mape[key] = round(sum(errors) / len(errors), 4)
        probabilities[key] = probability
    if not mape:
        return None
    closest = min(mape, key=lambda item: mape[item])
    total_probability = sum(probabilities.values())
    weighted = (
        round(sum(mape[key] * probabilities[key] for key in mape) / total_probability, 4)
        if total_probability > 0
        else None
    )
    return {
        "scenario_mape": mape,
        "closest_scenario": closest,
        "closest_probability_pct": probabilities[closest],
        "probability_weighted_mape": weighted,
    }


@dataclass(frozen=True)
class ScoredOutcome:
    """成绩单统计用的单条已结算周期。"""

    horizon_key: str
    caliber: str
    result_status: str
    direction_hit: bool | None
    rules_hit: str | None
    direction_probability_pct: float
    brier_score: float | None
    base_brier_score: float | None
    multiclass_brier_score: float | None
    climatology_brier_score: float | None


def _mean(values: Iterable[float | None]) -> float | None:
    """忽略缺失值的均值。"""
    items = [item for item in values if item is not None]
    return round(sum(items) / len(items), 6) if items else None


def summarize_scorecard(rows: Iterable[ScoredOutcome]) -> list[dict[str, object]]:
    """按周期 × 结算口径汇总预测成绩。

    经验增益 = 基础概率 Brier − 最终概率 Brier（正值表示经验调整让概率更准），
    只在两者都存在的样本上计算。

    Args:
        rows: 已结算周期。

    Returns:
        每个 (周期, 口径) 一项的统计字典，按周期固定顺序排列。
    """
    groups: dict[tuple[str, str], list[ScoredOutcome]] = {}
    for row in rows:
        groups.setdefault((row.horizon_key, row.caliber), []).append(row)
    order = {key: index for index, key in enumerate(HORIZON_DAYS)}
    result: list[dict[str, object]] = []
    for (horizon_key, caliber), items in sorted(
        groups.items(), key=lambda pair: (order.get(pair[0][0], 99), pair[0][1])
    ):
        scored = [item for item in items if item.direction_hit is not None]
        hits = sum(1 for item in scored if item.direction_hit)
        ruled = [item for item in scored if item.rules_hit is not None]
        paired = [
            item
            for item in scored
            if item.base_brier_score is not None and item.brier_score is not None
        ]
        calibration = []
        for low, high in CALIBRATION_BUCKETS:
            bucket = [
                item for item in scored if low <= item.direction_probability_pct < high
            ]
            if not bucket:
                continue
            calibration.append(
                {
                    "low_pct": low,
                    "high_pct": min(high, 100.0),
                    "count": len(bucket),
                    "mean_probability_pct": round(
                        sum(item.direction_probability_pct for item in bucket) / len(bucket), 2
                    ),
                    "hit_rate_pct": round(
                        sum(1 for item in bucket if item.direction_hit) / len(bucket) * 100, 2
                    ),
                }
            )
        result.append(
            {
                "horizon_key": horizon_key,
                "caliber": caliber,
                "resolved": len(items),
                "scored": len(scored),
                "unscorable": sum(1 for item in items if item.result_status == "unscorable"),
                "invalidated": sum(1 for item in items if item.result_status == "invalidated"),
                "direction_hit_rate_pct": (
                    round(hits / len(scored) * 100, 2) if scored else None
                ),
                "rules_all_hit_rate_pct": (
                    round(sum(1 for item in ruled if item.rules_hit == "all") / len(ruled) * 100, 2)
                    if ruled
                    else None
                ),
                "mean_brier": _mean(item.brier_score for item in scored),
                "mean_base_brier": _mean(item.base_brier_score for item in scored),
                "mean_multiclass_brier": _mean(item.multiclass_brier_score for item in scored),
                "mean_climatology_brier": _mean(
                    item.climatology_brier_score for item in scored
                ),
                "experience_gain": (
                    round(
                        sum(item.base_brier_score - item.brier_score for item in paired)  # type: ignore[operator]
                        / len(paired),
                        6,
                    )
                    if paired
                    else None
                ),
                "calibration": calibration,
            }
        )
    return result


BASE_RATE_DEVIATION_LIMIT_PCT = 15.0
"""技术基础概率偏离历史无条件基率超过该百分点时，必须写明偏离理由。"""


@dataclass(frozen=True)
class BaseRateDimension:
    """历史基率的一个条件维度。

    ``edges`` 为空时按样本三分位切桶；否则按给定分界切桶。
    """

    name: str
    label: str
    feature_key: str
    edges: tuple[float, ...] | None = None
    bucket_labels: tuple[str, ...] = ("低", "中", "高")


@dataclass(frozen=True)
class BaseRateCell:
    """一组样本在给定周期后的方向频率。"""

    dimension: str
    bucket: str
    samples: int
    effective_samples: float
    rates_pct: dict[str, float]
    wilson_low_pct: dict[str, float]
    wilson_high_pct: dict[str, float]


@dataclass(frozen=True)
class BaseRateResult:
    """单指数单周期的历史基率。"""

    horizon_key: str
    sample_start: date
    sample_end: date
    unconditional: BaseRateCell
    conditional: list[BaseRateCell]


def _rate_cell(
    dimension: str, bucket: str, outcomes: Sequence[str], horizon_days: int
) -> BaseRateCell:
    """把实际方向序列汇总为频率与按有效样本计算的 Wilson 区间。"""
    total = len(outcomes)
    effective = total / horizon_days
    rates: dict[str, float] = {}
    lows: dict[str, float] = {}
    highs: dict[str, float] = {}
    for direction in ("bullish", "neutral", "bearish"):
        share = (sum(1 for item in outcomes if item == direction) / total) if total else 0.0
        rates[direction] = round(share * 100.0, 2)
        n_eff = int(effective)
        if n_eff >= 1:
            low, high = wilson_interval(round(share * n_eff), n_eff)
        else:
            low, high = 0.0, 100.0
        lows[direction] = round(low, 2)
        highs[direction] = round(high, 2)
    return BaseRateCell(
        dimension=dimension,
        bucket=bucket,
        samples=total,
        effective_samples=round(effective, 1),
        rates_pct=rates,
        wilson_low_pct=lows,
        wilson_high_pct=highs,
    )


def _tercile_edges(values: Sequence[float]) -> tuple[float, float] | None:
    """样本三分位分界；样本少于 3 个时返回 None。"""
    ordered = sorted(values)
    if len(ordered) < 3:
        return None
    return ordered[len(ordered) // 3], ordered[(2 * len(ordered)) // 3]


def _bucket_index(value: float, edges: Sequence[float]) -> int:
    """按分界返回桶序号：小于第一个分界为 0，依次递增。"""
    for index, edge in enumerate(edges):
        if value < edge:
            return index
    return len(edges)


def compute_base_rates(
    dates: Sequence[date],
    closes: Sequence[float],
    rows: Sequence[Mapping[str, float | None]],
    *,
    horizon_key: str,
    current_row: Mapping[str, float | None],
    dimensions: Sequence[BaseRateDimension],
) -> BaseRateResult | None:
    """计算主指数在给定周期后的历史方向频率（无条件与按当前状态分桶）。

    只使用结果窗口已在序列内完整走完的样本，因此序列截止到基准日即无前视。
    各维度单独分桶，只返回当前状态所在的桶；窗口重叠，有效样本数按样本数 / 周期天数折算。

    Args:
        dates: 升序交易日，最后一个为基准日。
        closes: 与 ``dates`` 对齐的收盘价。
        rows: 与 ``dates`` 对齐的特征行。
        horizon_key: 预测周期。
        current_row: 基准日特征。
        dimensions: 条件维度。

    Returns:
        基率结果；可用样本为空时返回 None。
    """
    horizon_days = HORIZON_DAYS[validate_horizon(horizon_key)]
    usable = len(closes) - horizon_days
    if usable <= 0:
        return None
    outcomes: list[str] = []
    for index in range(usable):
        base = float(closes[index])
        if base <= 0:
            outcomes.append("")
            continue
        change = (float(closes[index + horizon_days]) / base - 1.0) * 100.0
        outcomes.append(realized_direction(change, horizon_key))
    valid = [index for index in range(usable) if outcomes[index]]
    if not valid:
        return None
    conditional: list[BaseRateCell] = []
    for dimension in dimensions:
        current = current_row.get(dimension.feature_key)
        if current is None or not math.isfinite(current):
            continue
        sample_values = [
            (index, rows[index].get(dimension.feature_key)) for index in valid
        ]
        finite = [
            (index, float(value))
            for index, value in sample_values
            if value is not None and math.isfinite(value)
        ]
        edges = dimension.edges or _tercile_edges([value for _index, value in finite])
        if edges is None:
            continue
        bucket = _bucket_index(float(current), edges)
        members = [outcomes[index] for index, value in finite if _bucket_index(value, edges) == bucket]
        label = dimension.bucket_labels[bucket] if bucket < len(dimension.bucket_labels) else str(bucket)
        conditional.append(
            _rate_cell(f"{dimension.name}", f"{dimension.label}{label}", members, horizon_days)
        )
    return BaseRateResult(
        horizon_key=horizon_key,
        sample_start=dates[valid[0]],
        sample_end=dates[valid[-1]],
        unconditional=_rate_cell(
            "unconditional", "全部样本", [outcomes[index] for index in valid], horizon_days
        ),
        conditional=conditional,
    )


StyleOutcome = Literal["numerator", "neutral", "denominator"]
STYLE_OUTCOMES: tuple[StyleOutcome, ...] = ("numerator", "neutral", "denominator")
"""风格对三分类：分子占优 / 中性 / 分母占优。"""

STYLE_RESOLUTION_CALIBER = "style_pair_v1"
"""风格对判断的结算口径：20 日比值变化按各轴中性带三分类，记命中、Brier 与基率 Brier。"""


@dataclass(frozen=True)
class StylePair:
    """一组固定风格对：比值 = 分子指数 / 分母指数，分子统一放大盘或防御一侧。"""

    key: str
    label: str
    numerator_code: str
    numerator_name: str
    denominator_code: str
    denominator_name: str
    neutral_band_pct: float
    """20 日比值变化落在 ±带宽内视为中性。"""


STYLE_PAIRS: dict[str, StylePair] = {
    "size": StylePair(
        key="size",
        label="规模轴",
        numerator_code="000016",
        numerator_name="上证50",
        denominator_code="000852",
        denominator_name="中证1000",
        neutral_band_pct=2.5,
    ),
    "risk": StylePair(
        key="risk",
        label="风险轴",
        numerator_code="H30269",
        numerator_name="红利低波",
        denominator_code="399673",
        denominator_name="创业板50",
        neutral_band_pct=3.5,
    ),
}
"""个人预测必须逐一判断的风格对。

中性带按 2016 年以来 20 日比值变化分布标定，使中性样本约占三分之一：规模轴 ±2.5% 时
中性 33%、分子占优 36%、分母占优 31%；风险轴波动更大，±3.5% 时中性 32%、36%、32%。
分子都在大盘 / 防御一侧，两轴判断相同即为两轴一致。
"""


def ratio_price_series(ratios: Sequence[float]) -> PriceSeries:
    """把风格对比值构造为只有收盘的价格序列（高 = 低 = 收），供摆动点与技术结构叠加使用。

    Raises:
        ValueError: 比值存在非正或非有限数。
    """
    values = [float(item) for item in ratios]
    return PriceSeries(highs=list(values), lows=list(values), closes=list(values))


def style_ratio_change_pct(
    numerator_closes: Sequence[float | None], denominator_closes: Sequence[float | None]
) -> float | None:
    """风格对比值在区间首尾之间的变化（%）。

    Args:
        numerator_closes: 分子指数逐日收盘，首个为基准日。
        denominator_closes: 分母指数逐日收盘，与分子对齐。

    Returns:
        ``(比值末 / 比值初 − 1) × 100``；任一收盘缺失或非正时返回 None。
    """
    if len(numerator_closes) < 2 or len(numerator_closes) != len(denominator_closes):
        return None
    if any(item is None or item <= 0 for item in numerator_closes) or any(
        item is None or item <= 0 for item in denominator_closes
    ):
        return None
    start = float(numerator_closes[0]) / float(denominator_closes[0])  # type: ignore[arg-type]
    end = float(numerator_closes[-1]) / float(denominator_closes[-1])  # type: ignore[arg-type]
    return round((end / start - 1.0) * 100.0, 4)


def realized_style_outcome(change_pct: float, pair_key: str) -> StyleOutcome:
    """按风格对中性带把比值变化映射为三分类结果。

    Args:
        change_pct: 20 日比值变化（%）。
        pair_key: 风格对键。

    Returns:
        numerator / neutral / denominator。

    Raises:
        ValueError: 风格对键未知时抛出。
    """
    pair = STYLE_PAIRS.get(pair_key)
    if pair is None:
        raise ValueError(f"未知风格对：{pair_key}")
    if change_pct > pair.neutral_band_pct:
        return "numerator"
    if change_pct < -pair.neutral_band_pct:
        return "denominator"
    return "neutral"


def style_base_rates(
    numerator_closes: Sequence[float],
    denominator_closes: Sequence[float],
    *,
    pair_key: str,
    horizon_days: int = PATH_FORECAST_DAYS,
) -> dict[str, object] | None:
    """风格对 20 日比值三分类的历史无条件频率。

    只使用结果窗口在序列内走完的样本，序列截止到基准日即无前视；窗口重叠，有效样本数按
    样本数 / 周期天数折算。

    Args:
        numerator_closes: 分子指数升序收盘（已与分母按交易日对齐）。
        denominator_closes: 分母指数升序收盘。
        pair_key: 风格对键。
        horizon_days: 结果窗口交易日数。

    Returns:
        ``{"samples", "effective_samples", "rates_pct"}``；样本不足时返回 None。
    """
    usable = min(len(numerator_closes), len(denominator_closes)) - horizon_days
    if usable <= 0:
        return None
    outcomes: list[StyleOutcome] = []
    for index in range(usable):
        change = style_ratio_change_pct(
            [numerator_closes[index], numerator_closes[index + horizon_days]],
            [denominator_closes[index], denominator_closes[index + horizon_days]],
        )
        if change is not None:
            outcomes.append(realized_style_outcome(change, pair_key))
    if not outcomes:
        return None
    total = len(outcomes)
    return {
        "samples": total,
        "effective_samples": round(total / horizon_days, 1),
        "rates_pct": {
            key: round(sum(1 for item in outcomes if item == key) / total * 100.0, 2)
            for key in STYLE_OUTCOMES
        },
    }


def score_style_view(
    *,
    pair_key: str,
    probabilities: Mapping[str, float],
    call: str,
    call_probability_pct: float,
    reference_probability_pct: float | None,
    change_pct: float | None,
) -> dict[str, object]:
    """按 ``style_pair_v1`` 口径结算一个风格对判断。

    Args:
        pair_key: 风格对键。
        probabilities: 三分类概率百分比。
        call: 判断类别（概率最高者）。
        call_probability_pct: 判断类别的概率。
        reference_probability_pct: 同类别历史无条件频率，缺失时不计基率 Brier。
        change_pct: 实际 20 日比值变化；缺失时记为不可计分。

    Returns:
        写入 ``metrics_json["style_scores"]`` 的单条结算结果。
    """
    result: dict[str, object] = {
        "pair_key": pair_key,
        "resolution_caliber": STYLE_RESOLUTION_CALIBER,
        "call": call,
        "call_probability_pct": call_probability_pct,
        "change_pct": change_pct,
        "realized": None,
        "call_hit": None,
        "brier_score": None,
        "multiclass_brier_score": None,
        "climatology_brier_score": None,
    }
    if change_pct is None:
        return result
    realized = realized_style_outcome(change_pct, pair_key)
    hit = realized == call
    total = sum(float(probabilities.get(key, 0.0)) for key in STYLE_OUTCOMES)
    distribution: dict[str, float] | None = (
        {key: float(probabilities.get(key, 0.0)) / total for key in STYLE_OUTCOMES}
        if total > 0
        else None
    )
    result.update(
        realized=realized,
        call_hit=hit,
        brier_score=_binary_brier(call_probability_pct, hit),
        multiclass_brier_score=multiclass_brier(distribution, realized, STYLE_OUTCOMES),
        climatology_brier_score=_binary_brier(reference_probability_pct, hit),
    )
    return result


def style_axes_alignment(calls: Mapping[str, str]) -> Literal["aligned", "diverged"] | None:
    """判断两轴风格判断是否一致。

    两轴都给出非中性判断且同侧为一致，异侧为背离；任一轴中性或缺失时返回 None。

    Args:
        calls: 风格对键 → 判断类别。

    Returns:
        aligned / diverged / None。
    """
    values = [calls.get(key) for key in STYLE_PAIRS]
    if any(item not in {"numerator", "denominator"} for item in values):
        return None
    return "aligned" if len(set(values)) == 1 else "diverged"


@dataclass(frozen=True)
class ScoredStyle:
    """风格成绩单统计用的单条已结算风格判断。"""

    pair_key: str
    call_hit: bool | None
    call_probability_pct: float
    brier_score: float | None
    multiclass_brier_score: float | None
    climatology_brier_score: float | None
    alignment: str | None


def _hit_rate(items: Sequence[ScoredStyle]) -> float | None:
    """命中率（%）；没有样本时为 None。"""
    if not items:
        return None
    return round(sum(1 for item in items if item.call_hit) / len(items) * 100, 2)


def summarize_style_scorecard(rows: Iterable[ScoredStyle]) -> list[dict[str, object]]:
    """按风格对汇总风格判断成绩，并按两轴一致 / 背离分组统计命中率。

    Args:
        rows: 已结算风格判断。

    Returns:
        每个风格对一项的统计字典，按 ``STYLE_PAIRS`` 顺序排列；没有样本的风格对不输出。
    """
    groups: dict[str, list[ScoredStyle]] = {}
    for row in rows:
        groups.setdefault(row.pair_key, []).append(row)
    result: list[dict[str, object]] = []
    for key, pair in STYLE_PAIRS.items():
        items = groups.get(key)
        if not items:
            continue
        scored = [item for item in items if item.call_hit is not None]
        aligned = [item for item in scored if item.alignment == "aligned"]
        diverged = [item for item in scored if item.alignment == "diverged"]
        result.append(
            {
                "pair_key": key,
                "label": pair.label,
                "resolved": len(items),
                "scored": len(scored),
                "hit_rate_pct": _hit_rate(scored),
                "mean_brier": _mean(item.brier_score for item in scored),
                "mean_multiclass_brier": _mean(item.multiclass_brier_score for item in scored),
                "mean_climatology_brier": _mean(item.climatology_brier_score for item in scored),
                "aligned_scored": len(aligned),
                "aligned_hit_rate_pct": _hit_rate(aligned),
                "diverged_scored": len(diverged),
                "diverged_hit_rate_pct": _hit_rate(diverged),
            }
        )
    return result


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
