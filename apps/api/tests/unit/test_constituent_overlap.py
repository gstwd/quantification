"""成分对比纯函数测试：权重归一化、集合相似度、行业构成与行业归属取样。"""

from __future__ import annotations

from datetime import date

import pytest

from quant_etf_api.domain.industry.membership import (
    current_membership_counts,
    current_membership_map,
)
from quant_etf_api.domain.market_data.constituent_overlap import (
    UNMAPPED_INDUSTRY,
    aggregate_industry_exposure,
    compare_constituents,
    normalize_weights,
)


def test_normalize_weights_full_weights_sum_to_one() -> None:
    """全部有权重时按权重归一化并标注口径。"""
    weights, basis, missing = normalize_weights({"a": 2.0, "b": 6.0})
    assert basis == "index_weight"
    assert missing == 0
    assert weights == pytest.approx({"a": 0.25, "b": 0.75})


def test_normalize_weights_missing_falls_back_to_equal() -> None:
    """不允许部分权重时，任一缺失整体退回等权，避免量纲混用。"""
    weights, basis, missing = normalize_weights({"a": 2.0, "b": None, "c": 1.0})
    assert basis == "equal"
    assert missing == 0
    assert weights == pytest.approx({"a": 1 / 3, "b": 1 / 3, "c": 1 / 3})


def test_normalize_weights_partial_excludes_missing() -> None:
    """允许部分权重时缺失股票权重为 0，并计入未加权数。"""
    weights, basis, missing = normalize_weights(
        {"a": 1.0, "b": None, "c": 3.0}, weighted_basis="circ_mv", allow_partial=True
    )
    assert basis == "circ_mv"
    assert missing == 1
    assert weights == pytest.approx({"a": 0.25, "b": 0.0, "c": 0.75})


def test_normalize_weights_all_missing_partial_is_equal() -> None:
    """全部缺失时即使允许部分权重也退回等权。"""
    weights, basis, _ = normalize_weights({"a": None, "b": None}, allow_partial=True)
    assert basis == "equal"
    assert weights == pytest.approx({"a": 0.5, "b": 0.5})


def test_normalize_weights_empty() -> None:
    """空成分返回空字典。"""
    assert normalize_weights({}) == ({}, "equal", 0)


def test_compare_identical() -> None:
    """完全相同的成分：Jaccard、覆盖率、权重重叠均为 1。"""
    side = {"a": 0.4, "b": 0.6}
    overlap = compare_constituents(side, side)
    assert overlap.intersection_count == 2
    assert overlap.jaccard == pytest.approx(1.0)
    assert overlap.left_coverage == pytest.approx(1.0)
    assert overlap.right_coverage == pytest.approx(1.0)
    assert overlap.weighted_overlap == pytest.approx(1.0)


def test_compare_disjoint() -> None:
    """完全不重合：交集与比例指标为 0。"""
    overlap = compare_constituents({"a": 1.0}, {"b": 0.5, "c": 0.5})
    assert overlap.intersection_count == 0
    assert overlap.left_only_count == 1
    assert overlap.right_only_count == 2
    assert overlap.union_count == 3
    assert overlap.jaccard == 0.0
    assert overlap.weighted_overlap == 0.0


def test_compare_partial() -> None:
    """部分重合：覆盖率按各自成分数，权重重叠取两侧较小权重之和。"""
    left = {"a": 0.5, "b": 0.3, "c": 0.2}
    right = {"b": 0.6, "c": 0.1, "d": 0.3}
    overlap = compare_constituents(left, right)
    assert overlap.intersection_count == 2
    assert overlap.jaccard == pytest.approx(2 / 4)
    assert overlap.left_coverage == pytest.approx(2 / 3)
    assert overlap.right_coverage == pytest.approx(2 / 3)
    assert overlap.left_weight_in_common == pytest.approx(0.5)
    assert overlap.right_weight_in_common == pytest.approx(0.7)
    assert overlap.weighted_overlap == pytest.approx(0.3 + 0.1)


def test_compare_empty_side() -> None:
    """一侧为空时比例指标为 0，不除零。"""
    overlap = compare_constituents({}, {"a": 1.0})
    assert overlap.jaccard == 0.0
    assert overlap.left_coverage == 0.0
    assert overlap.right_coverage == 0.0


def test_aggregate_industry_exposure_with_unmapped() -> None:
    """按行业汇总权重，未映射股票归入未归类桶，结果按权重降序。"""
    rows = aggregate_industry_exposure(
        {"a": 0.5, "b": 0.2, "c": 0.2, "d": 0.1},
        {"a": "801780", "b": "801080", "c": "801080"},
    )
    assert [(row.industry_code, row.member_count) for row in rows] == [
        ("801780", 1),
        ("801080", 2),
        (UNMAPPED_INDUSTRY, 1),
    ]
    assert rows[1].weight == pytest.approx(0.4)
    assert sum(row.weight for row in rows) == pytest.approx(1.0)


def test_current_membership_map_takes_latest_event_before_end() -> None:
    """每只股票取不晚于截止日的最新归属，忽略之后的事件。"""
    events = [
        ("600000", "801780", date(2021, 1, 1)),
        ("000001", "801080", date(2021, 1, 1)),
        ("000001", "801780", date(2023, 6, 1)),
        ("000001", "801010", date(2025, 1, 1)),
        ("300001", "801010", date(2026, 1, 1)),
    ]
    mapping = current_membership_map(events, end_date=date(2024, 12, 31))
    assert mapping == {"600000": "801780", "000001": "801780"}
    assert current_membership_counts(events, end_date=date(2024, 12, 31)) == {"801780": 2}
