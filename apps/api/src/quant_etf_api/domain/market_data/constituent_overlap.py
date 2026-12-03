"""成分股集合对比纯函数：权重归一化、交集与相似度、行业构成聚合。

供指数详情页「成分对比 / 行业构成」只读视图使用，不依赖数据库。
权重口径：两侧权重各自归一化到 1 后再比较；无完整权重时按等权处理，
避免权重与等权混用造成量纲错误。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

WeightBasis = Literal["index_weight", "circ_mv", "equal"]

UNMAPPED_INDUSTRY = "__unmapped__"


def normalize_weights(
    raw: Mapping[str, float | None],
    *,
    weighted_basis: WeightBasis = "index_weight",
    allow_partial: bool = False,
) -> tuple[dict[str, float], WeightBasis, int]:
    """把成分原始权重归一化为合计 1 的权重字典。

    Args:
        raw: 股票代码 → 原始权重（None 表示缺失）。
        weighted_basis: 权重可用时返回的口径标签。
        allow_partial: True 时缺失权重的股票不参与加权（权重记 0）；
            False 时只要有缺失就整体退回等权。

    Returns:
        ``(归一化权重, 实际口径, 未参与加权的股票数)``。全部缺失或合计非正时退回等权。
    """
    if not raw:
        return {}, "equal", 0
    valid = {code: float(value) for code, value in raw.items() if value is not None and value > 0}
    missing = len(raw) - len(valid)
    total = sum(valid.values())
    usable = total > 0 and (allow_partial or missing == 0)
    if not usable:
        share = 1.0 / len(raw)
        return {code: share for code in raw}, "equal", 0
    weights = {code: valid.get(code, 0.0) / total for code in raw}
    return weights, weighted_basis, missing


@dataclass(frozen=True)
class ConstituentOverlap:
    """两组成分的集合与权重相似度指标。"""

    left_count: int
    right_count: int
    intersection_count: int
    left_only_count: int
    right_only_count: int
    union_count: int
    jaccard: float
    left_coverage: float
    right_coverage: float
    left_weight_in_common: float
    right_weight_in_common: float
    weighted_overlap: float


def compare_constituents(
    left: Mapping[str, float],
    right: Mapping[str, float],
) -> ConstituentOverlap:
    """计算两组（已归一化）成分权重的交集、Jaccard、覆盖率与权重重叠。

    Args:
        left: 左侧股票代码 → 归一化权重。
        right: 右侧股票代码 → 归一化权重。

    Returns:
        ``ConstituentOverlap``；任一侧为空时比例指标为 0。
    """
    left_codes = set(left)
    right_codes = set(right)
    common = left_codes & right_codes
    union = left_codes | right_codes
    return ConstituentOverlap(
        left_count=len(left_codes),
        right_count=len(right_codes),
        intersection_count=len(common),
        left_only_count=len(left_codes - right_codes),
        right_only_count=len(right_codes - left_codes),
        union_count=len(union),
        jaccard=_ratio(len(common), len(union)),
        left_coverage=_ratio(len(common), len(left_codes)),
        right_coverage=_ratio(len(common), len(right_codes)),
        left_weight_in_common=sum(left[code] for code in common),
        right_weight_in_common=sum(right[code] for code in common),
        weighted_overlap=sum(min(left[code], right[code]) for code in common),
    )


@dataclass(frozen=True)
class IndustryExposureRow:
    """指数在单个申万一级行业上的权重暴露。"""

    industry_code: str
    weight: float
    member_count: int


def aggregate_industry_exposure(
    weights: Mapping[str, float],
    stock_industry: Mapping[str, str],
) -> list[IndustryExposureRow]:
    """把成分权重按申万一级行业汇总（未映射股票归入 ``UNMAPPED_INDUSTRY``）。

    Args:
        weights: 股票代码 → 归一化权重。
        stock_industry: 股票代码 → 行业代码。

    Returns:
        按权重降序（同权重按行业代码升序）的行业暴露列表。
    """
    buckets: dict[str, list[float]] = {}
    for code, weight in weights.items():
        industry = stock_industry.get(code, UNMAPPED_INDUSTRY)
        bucket = buckets.setdefault(industry, [0.0, 0.0])
        bucket[0] += weight
        bucket[1] += 1
    rows = [
        IndustryExposureRow(industry_code=code, weight=value[0], member_count=int(value[1]))
        for code, value in buckets.items()
    ]
    rows.sort(key=lambda row: (-row.weight, row.industry_code))
    return rows


def _ratio(numerator: int, denominator: int) -> float:
    """安全比例：分母为 0 时返回 0。"""
    return numerator / denominator if denominator else 0.0
