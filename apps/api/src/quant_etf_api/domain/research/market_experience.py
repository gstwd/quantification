"""个人经验卡的规则判断、历史事件聚类与成熟度评估。"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from statistics import NormalDist
from typing import Literal

TriggerLogic = Literal["all", "any"]
ComparisonOperator = Literal["gt", "gte", "lt", "lte", "eq", "neq"]
OutcomeMetric = Literal[
    "end_return_pct",
    "max_return_pct",
    "min_return_pct",
    "max_drawdown_pct",
    "relative_end_return_pct",
]

_OPERATORS: dict[str, str] = {
    "gt": ">",
    "gte": ">=",
    "lt": "<",
    "lte": "<=",
    "eq": "==",
    "neq": "!=",
}


@dataclass(frozen=True)
class ExperienceCondition:
    """经验规则中的单个特征条件。"""

    feature: str
    operator: ComparisonOperator
    threshold: float


@dataclass(frozen=True)
class ExperienceTrigger:
    """回看窗口内的触发定义。"""

    logic: TriggerLogic
    lookback_days: int
    minimum_days: int
    conditions: tuple[ExperienceCondition, ...]

    def __post_init__(self) -> None:
        """校验窗口与条件数量。"""
        if not self.conditions:
            raise ValueError("经验触发至少需要一个条件")
        if self.logic not in ("all", "any"):
            raise ValueError("经验触发 logic 必须是 all 或 any")
        if self.lookback_days < 1:
            raise ValueError("lookback_days 必须大于 0")
        if not 1 <= self.minimum_days <= self.lookback_days:
            raise ValueError("minimum_days 必须位于 1 和 lookback_days 之间")
        for condition in self.conditions:
            validate_operator(condition.operator)


@dataclass(frozen=True)
class ExperienceOutcome:
    """经验在指定周期内的可计算结果定义。"""

    horizon_key: str
    horizon_days: int
    metric: OutcomeMetric
    operator: ComparisonOperator
    threshold: float
    benchmark_index_code: str | None = None

    def __post_init__(self) -> None:
        """校验结果口径。"""
        expected_days = {
            "next_day": 1,
            "next_week": 5,
            "next_month": 20,
            "next_year": 252,
        }
        if expected_days.get(self.horizon_key) != self.horizon_days:
            raise ValueError("经验结果周期与交易日数不匹配")
        if self.metric not in {
            "end_return_pct",
            "max_return_pct",
            "min_return_pct",
            "max_drawdown_pct",
            "relative_end_return_pct",
        }:
            raise ValueError("未知经验结果 metric")
        if self.metric == "relative_end_return_pct" and not self.benchmark_index_code:
            raise ValueError("相对收益结果必须指定 benchmark_index_code")
        validate_operator(self.operator)


@dataclass(frozen=True)
class ExperienceRule:
    """一个经验版本的完整可执行规则。"""

    index_code: str
    trigger: ExperienceTrigger
    outcomes: tuple[ExperienceOutcome, ...]
    cooldown_days: int

    def __post_init__(self) -> None:
        """校验索引、周期与冷却期。"""
        if not self.index_code.strip():
            raise ValueError("经验规则必须指定 index_code")
        if not self.outcomes:
            raise ValueError("经验规则至少需要一个结果周期")
        horizons = [item.horizon_key for item in self.outcomes]
        if len(horizons) != len(set(horizons)):
            raise ValueError("同一经验结果周期不能重复")
        if self.cooldown_days < 1:
            raise ValueError("cooldown_days 必须大于 0")


@dataclass(frozen=True)
class ExperienceCaseResult:
    """单次经验触发的结算结果。"""

    occurrence_date: date
    horizon_key: str
    segment: Literal["discovery", "holdout", "prospective"]
    outcome_status: Literal["hit", "partial", "miss", "unscorable", "not_triggered"]
    trigger_values: Mapping[str, float | None]
    outcome_metric: str | None = None
    outcome_value: float | None = None


@dataclass(frozen=True)
class EvidenceSummary:
    """一个经验版本的证据汇总。"""

    independent_cases: int
    discovery_cases: int
    holdout_cases: int
    prospective_cases: int
    hits: int
    partial_hits: int
    misses: int
    unscorable: int
    hit_rate_pct: float
    baseline_rate_pct: float
    lift_pp: float
    wilson_low_pct: float
    wilson_high_pct: float


@dataclass(frozen=True)
class PromotionThresholds:
    """经验成熟度晋级门槛。"""

    candidate_min_cases: int = 20
    candidate_min_holdout_cases: int = 8
    validated_min_cases: int = 50
    validated_min_holdout_cases: int = 10
    validated_min_prospective_cases: int = 20


@dataclass(frozen=True)
class PromotionAssessment:
    """一次成熟度评估结果。"""

    current: str
    recommended: str
    eligible: bool
    reasons: tuple[str, ...]
    evidence: EvidenceSummary


def validate_operator(operator: str) -> str:
    """校验比较运算符。

    Args:
        operator: 运算符代码。

    Returns:
        原样返回合法代码。

    Raises:
        ValueError: 运算符不受支持。
    """
    if operator not in _OPERATORS:
        raise ValueError(f"不支持的比较运算符：{operator}")
    return operator


def compare(value: float, operator: ComparisonOperator, threshold: float) -> bool:
    """按白名单运算符比较数值。

    Args:
        value: 当前值。
        operator: 比较运算符。
        threshold: 阈值。

    Returns:
        比较结果。
    """
    if operator == "gt":
        return value > threshold
    if operator == "gte":
        return value >= threshold
    if operator == "lt":
        return value < threshold
    if operator == "lte":
        return value <= threshold
    if operator == "eq":
        return math.isclose(value, threshold, abs_tol=1e-9)
    if operator == "neq":
        return not math.isclose(value, threshold, abs_tol=1e-9)
    raise ValueError(f"不支持的比较运算符：{operator}")


def condition_matches(
    condition: ExperienceCondition,
    feature_value: float | None,
) -> bool:
    """判断一个条件在给定特征值下是否命中。

    缺失值不命中，避免把缺失当作条件成立。

    Args:
        condition: 条件定义。
        feature_value: 当前特征值。

    Returns:
        是否命中。
    """
    if feature_value is None or not math.isfinite(feature_value):
        return False
    return compare(feature_value, condition.operator, condition.threshold)


def match_conditions(
    conditions: Sequence[ExperienceCondition],
    logic: TriggerLogic,
    row: Mapping[str, float | None],
) -> bool:
    """按 all / any 判断单日条件组是否成立；缺失特征按不满足处理。

    Args:
        conditions: 条件列表。
        logic: all 或 any。
        row: 当日特征。

    Returns:
        条件组是否成立。
    """
    values = [condition_matches(item, row.get(item.feature)) for item in conditions]
    return all(values) if logic == "all" else any(values)


def evaluate_trigger_series(
    rows: Sequence[Mapping[str, float | None]],
    trigger: ExperienceTrigger,
) -> list[bool]:
    """对连续交易日特征行计算每日触发状态。

    每日先按 ``all`` 或 ``any`` 判断条件组；再在回看窗口内要求至少
    ``minimum_days`` 日满足条件组。

    Args:
        rows: 按交易日升序的特征映射列表。
        trigger: 触发定义。

    Returns:
        与 rows 等长的触发状态列表。
    """
    daily_matches: list[bool] = []
    for row in rows:
        values = [condition_matches(item, row.get(item.feature)) for item in trigger.conditions]
        daily_matches.append(all(values) if trigger.logic == "all" else any(values))
    result: list[bool] = []
    for index in range(len(rows)):
        start = max(0, index - trigger.lookback_days + 1)
        result.append(sum(daily_matches[start : index + 1]) >= trigger.minimum_days)
    return result


def select_independent_events(
    dates: Sequence[date],
    trigger_flags: Sequence[bool],
    cooldown_days: int,
) -> list[int]:
    """从每日触发状态中选出非重叠事件起点。

    Args:
        dates: 有序交易日。
        trigger_flags: 与 dates 等长的每日触发状态。
        cooldown_days: 两个事件起点之间的最少交易日数。

    Returns:
        选中事件起点在 dates 中的索引。

    Raises:
        ValueError: 输入长度不一致或冷却期非法。
    """
    if len(dates) != len(trigger_flags):
        raise ValueError("dates 与 trigger_flags 长度必须一致")
    if cooldown_days < 1:
        raise ValueError("cooldown_days 必须大于 0")
    selected: list[int] = []
    last_index: int | None = None
    for index, active in enumerate(trigger_flags):
        if not active:
            continue
        if last_index is not None and index - last_index < cooldown_days:
            continue
        selected.append(index)
        last_index = index
    return selected


def outcome_value(
    closes: Sequence[float],
    start_index: int,
    outcome: ExperienceOutcome,
    benchmark_closes: Sequence[float] | None = None,
) -> float | None:
    """计算触发后的结果指标。

    Args:
        closes: 按日期升序的收盘价。
        start_index: 触发日索引。
        outcome: 结果定义。
        benchmark_closes: 可选基准收盘价序列，需与 closes 日期轴一致。

    Returns:
        结果百分比；未来数据不足时返回 None。
    """
    end_index = start_index + outcome.horizon_days
    if start_index < 0 or end_index >= len(closes):
        return None
    base = float(closes[start_index])
    if base <= 0:
        return None
    future = [float(item) for item in closes[start_index + 1 : end_index + 1]]
    if not future:
        return None
    returns = [(item / base - 1.0) * 100.0 for item in future]
    max_drawdown = 0.0
    running_peak = 100.0
    for value in future:
        relative = value / base * 100.0
        running_peak = max(running_peak, relative)
        max_drawdown = min(max_drawdown, (relative / running_peak - 1.0) * 100.0)
    peak = max(returns)
    if outcome.metric == "end_return_pct":
        return returns[-1]
    if outcome.metric == "max_return_pct":
        return peak
    if outcome.metric == "min_return_pct":
        return min(returns)
    if outcome.metric == "max_drawdown_pct":
        return max_drawdown
    if outcome.metric == "relative_end_return_pct":
        if benchmark_closes is None or len(benchmark_closes) != len(closes):
            return None
        benchmark_base = float(benchmark_closes[start_index])
        benchmark_end = float(benchmark_closes[end_index])
        if benchmark_base <= 0:
            return None
        benchmark_return = (benchmark_end / benchmark_base - 1.0) * 100.0
        return returns[-1] - benchmark_return
    return None


def outcome_matches(value: float | None, outcome: ExperienceOutcome) -> bool:
    """判断结果数值是否符合经验定义。"""
    if value is None:
        return False
    return compare(value, outcome.operator, outcome.threshold)


def wilson_interval(hits: int, total: int, confidence: float = 0.90) -> tuple[float, float]:
    """计算二项比例的 Wilson 置信区间（百分比）。

    Args:
        hits: 成功数。
        total: 样本数。
        confidence: 置信水平。

    Returns:
        (下限, 上限)，单位百分比；total 为 0 时返回 (0, 0)。
    """
    if total <= 0:
        return 0.0, 0.0
    if hits < 0 or hits > total:
        raise ValueError("hits 必须位于 0 和 total 之间")
    z = NormalDist().inv_cdf(1.0 - (1.0 - confidence) / 2.0)
    p = hits / total
    denominator = 1.0 + z * z / total
    center = (p + z * z / (2.0 * total)) / denominator
    margin = (
        z
        * math.sqrt(p * (1.0 - p) / total + z * z / (4.0 * total * total))
        / denominator
    )
    return max(0.0, center - margin) * 100.0, min(1.0, center + margin) * 100.0


def summarize_evidence(
    cases: Iterable[ExperienceCaseResult],
    *,
    baseline_rate_pct: float,
) -> EvidenceSummary:
    """汇总经验案例的分段证据。

    Args:
        cases: 已结算的独立案例。
        baseline_rate_pct: 同区间无条件基准命中率。

    Returns:
        证据摘要。
    """
    items = [item for item in cases if item.outcome_status != "not_triggered"]
    grouped: dict[date, list[ExperienceCaseResult]] = {}
    for item in items:
        grouped.setdefault(item.occurrence_date, []).append(item)

    def aggregate_status(rows: list[ExperienceCaseResult]) -> str:
        statuses = {item.outcome_status for item in rows}
        if statuses == {"hit"}:
            return "hit"
        if statuses == {"miss"}:
            return "miss"
        if statuses == {"unscorable"}:
            return "unscorable"
        return "partial"

    statuses = {
        occurrence: aggregate_status(rows) for occurrence, rows in grouped.items()
    }
    hits = sum(status == "hit" for status in statuses.values())
    partial = sum(status == "partial" for status in statuses.values())
    misses = sum(status == "miss" for status in statuses.values())
    unscorable = sum(status == "unscorable" for status in statuses.values())
    total = hits + partial + misses
    hit_rate = hits / total * 100.0 if total else 0.0
    low, high = wilson_interval(hits, total)
    return EvidenceSummary(
        independent_cases=total,
        discovery_cases=sum(
            rows[0].segment == "discovery" for rows in grouped.values()
        ),
        holdout_cases=sum(rows[0].segment == "holdout" for rows in grouped.values()),
        prospective_cases=sum(
            rows[0].segment == "prospective" for rows in grouped.values()
        ),
        hits=hits,
        partial_hits=partial,
        misses=misses,
        unscorable=unscorable,
        hit_rate_pct=round(hit_rate, 2),
        baseline_rate_pct=round(baseline_rate_pct, 2),
        lift_pp=round(hit_rate - baseline_rate_pct, 2),
        wilson_low_pct=round(low, 2),
        wilson_high_pct=round(high, 2),
    )


def assess_promotion(
    *,
    current: str,
    evidence: EvidenceSummary,
    thresholds: PromotionThresholds | None = None,
) -> PromotionAssessment:
    """评估经验卡的下一成熟度，结论仍需人工确认。

    Args:
        current: 当前成熟度。
        evidence: 汇总证据。
        thresholds: 晋级门槛。

    Returns:
        推荐成熟度与原因。
    """
    rules = thresholds or PromotionThresholds()
    reasons: list[str] = []
    recommended = current
    if current == "observing":
        if evidence.independent_cases < rules.candidate_min_cases:
            reasons.append(
                f"独立事件 {evidence.independent_cases} < {rules.candidate_min_cases}"
            )
        if evidence.holdout_cases < rules.candidate_min_holdout_cases:
            reasons.append(
                f"内部留出事件 {evidence.holdout_cases} < {rules.candidate_min_holdout_cases}"
            )
        if evidence.lift_pp <= 0:
            reasons.append("命中率未高于无条件基准")
        if not reasons:
            recommended = "candidate"
            reasons.append("达到候选证据门槛，等待人工确认")
    elif current == "candidate":
        if evidence.independent_cases < rules.validated_min_cases:
            reasons.append(
                f"独立事件 {evidence.independent_cases} < {rules.validated_min_cases}"
            )
        if evidence.holdout_cases < rules.validated_min_holdout_cases:
            reasons.append(
                f"内部留出事件 {evidence.holdout_cases} < "
                f"{rules.validated_min_holdout_cases}"
            )
        if evidence.prospective_cases < rules.validated_min_prospective_cases:
            reasons.append(
                f"前瞻事件 {evidence.prospective_cases} < "
                f"{rules.validated_min_prospective_cases}"
            )
        if evidence.wilson_low_pct <= evidence.baseline_rate_pct:
            reasons.append("命中率90% Wilson下限未高于无条件基准")
        if not reasons:
            recommended = "validated"
            reasons.append("达到已验证证据门槛，等待人工确认")
    return PromotionAssessment(
        current=current,
        recommended=recommended,
        eligible=recommended != current,
        reasons=tuple(reasons),
        evidence=evidence,
    )
