"""结构化特征条件的比较规则与二项比例置信区间。

日报观察项的确认 / 证伪规则与个人预测的推翻条件共用这里的条件判断。
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from statistics import NormalDist
from typing import Literal

TriggerLogic = Literal["all", "any"]
ComparisonOperator = Literal["gt", "gte", "lt", "lte", "eq", "neq"]

_OPERATORS: dict[str, str] = {
    "gt": ">",
    "gte": ">=",
    "lt": "<",
    "lte": "<=",
    "eq": "==",
    "neq": "!=",
}


@dataclass(frozen=True)
class FeatureCondition:
    """结构化规则中的单个特征条件。"""

    feature: str
    operator: ComparisonOperator
    threshold: float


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
    condition: FeatureCondition,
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
    conditions: Sequence[FeatureCondition],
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
    margin = z * math.sqrt(p * (1.0 - p) / total + z * z / (4.0 * total * total)) / denominator
    return max(0.0, center - margin) * 100.0, min(1.0, center + margin) * 100.0
