"""指数级 RRG/扩散因子计算测试（合成 panels，无 DB）。"""

from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest

from quant_etf_api.factors.base import FactorContext
from quant_etf_api.factors.builtins import index_panel_factors as index_panel_module
from quant_etf_api.factors.builtins.index_panel_factors import (
    IndexDiffusionRatioComputer,
    RRGIndustryMatchComputer,
)
from quant_etf_api.services.index_factor_panel_service import (
    IndexFactorPanelService,
    _INDUSTRY_SELECTION_CACHE,
)


def _dates(count: int, start: date = date(2024, 1, 2)) -> list[date]:
    """生成从 start 起连续的日期列表（每自然日视为交易日）。"""
    return [start + timedelta(days=i) for i in range(count)]


def _closes_series(base: float, step: float, days: int) -> dict[date, float]:
    """生成单调递增收盘序列（step>0 时全部上涨）。"""
    return {d: base + i * step for i, d in enumerate(_dates(days))}


def _close_panel(dates: list[date], closes: dict[str, dict[date, float]]) -> dict[str, Any]:
    """把 {股票: {日期: 收盘}} 转成面板装配层输出的 交易日 × 个股 收盘矩阵。"""
    codes = sorted(closes)
    values = np.full((len(dates), len(codes)), np.nan, dtype=np.float64)
    for j, code in enumerate(codes):
        for i, day in enumerate(dates):
            close = closes[code].get(day)
            if close is not None:
                values[i, j] = close
    return {
        "dates": list(dates),
        "stock_index": {code: j for j, code in enumerate(codes)},
        "values": values,
    }


def test_index_diffusion_ratio_basic() -> None:
    """MA 扩散快线为等权多头成分占比，双层平滑完成前返回 None。"""
    days = 333
    dates = _dates(days)
    members = ["stock_a", "stock_b"]
    membership = {
        "000300": {d: [{"stock_code": stock_code} for stock_code in members] for d in dates}
    }
    closes = {
        "stock_a": _closes_series(10.0, 0.1, days),
        "stock_b": _closes_series(10.0, -0.05, days),
    }
    ctx = FactorContext(
        index_bars={},
        panels={
            "calculation_dates": dates,
            "index_membership": membership,
            "stock_closes": _close_panel(dates, closes),
        },
    )
    computer = IndexDiffusionRatioComputer()
    result = computer.compute_batch("000300", dates, ctx)
    # 160 日趋势均线、150 日快线、25 日慢线完成前均保留带诊断信息的空值。
    assert result[dates[100]].numeric is None
    assert result[dates[331]].numeric == 50.0
    assert result[dates[331]].payload["slow_window_complete"] is False
    # A 站上 160 日均线、B 位于均线下方，等权快线为 50%。
    assert result[dates[-1]].numeric == 50.0
    assert result[dates[-1]].payload["slow_value"] == 50.0
    assert result[dates[-1]].payload["bullish"] is False


def test_index_diffusion_excludes_missing_current_close_from_denominator() -> None:
    """当日缺收盘成分不计分子和分母，2 多头 / 8 有效样本应为 25%。"""
    dates = _dates(333)
    members = [f"stock_{i}" for i in range(10)]
    membership = {"000300": {d: [{"stock_code": code} for code in members] for d in dates}}
    closes = {
        code: _closes_series(10.0, 0.1 if index < 2 else -0.1, len(dates))
        for index, code in enumerate(members)
    }
    for code in members[-2:]:
        for trade_date in dates[-20:]:
            closes[code].pop(trade_date)
    ctx = FactorContext(
        index_bars={},
        panels={
            "calculation_dates": dates,
            "index_membership": membership,
            "stock_closes": _close_panel(dates, closes),
        },
    )

    result = IndexDiffusionRatioComputer().compute("000300", dates[-1], ctx)

    # 快线包含最近 150 日：其中最后 20 日为 25%，此前 130 日为 20%。
    assert result.numeric == 20.6667
    assert result.payload["member_count"] == 10
    assert result.payload["valid_sample_count"] == 8
    assert result.payload["missing_sample_count"] == 2
    assert result.payload["bullish_sample_count"] == 2
    assert result.payload["raw_ratio"] == 0.25
    assert result.payload["fast_window_complete"] is True
    assert result.payload["slow_window_complete"] is True


def test_index_diffusion_missing_close_invalidates_smoothing_window() -> None:
    """快线窗口内任一日无有效样本时不得跳日压缩计算。"""
    dates = _dates(333)
    membership = {"000300": {d: [{"stock_code": "stock_a"}] for d in dates}}
    closes = {"stock_a": _closes_series(10.0, 0.1, len(dates))}
    closes["stock_a"].pop(dates[-10])
    ctx = FactorContext(
        index_bars={},
        panels={
            "calculation_dates": dates,
            "index_membership": membership,
            "stock_closes": _close_panel(dates, closes),
        },
    )

    result = IndexDiffusionRatioComputer().compute("000300", dates[-1], ctx)

    assert result.numeric is None
    assert result.payload["fast_window_complete"] is False


def test_index_diffusion_prefers_complete_index_weights() -> None:
    """成分权重齐全时，扩散比例按指数权重而非股票数量聚合。"""
    dates = _dates(333)
    membership = {
        "000300": {
            d: [
                {"stock_code": "stock_a", "weight": 0.2},
                {"stock_code": "stock_b", "weight": 0.8},
            ]
            for d in dates
        }
    }
    ctx = FactorContext(
        index_bars={},
        panels={
            "calculation_dates": dates,
            "index_membership": membership,
            "stock_closes": _close_panel(
                dates,
                {
                    "stock_a": _closes_series(10.0, 0.1, len(dates)),
                    "stock_b": _closes_series(10.0, -0.1, len(dates)),
                },
            ),
        },
    )

    value = IndexDiffusionRatioComputer().compute("000300", dates[-1], ctx)

    assert value.numeric == 20.0
    assert value.payload["weighting_mode"] == "index_weight"


def test_index_diffusion_ratio_no_membership_none() -> None:
    """无成分覆盖的指数返回 None（调用方按缺失处理）。"""
    dates = _dates(30)
    ctx = FactorContext(index_bars={}, panels={})
    value = IndexDiffusionRatioComputer().compute("399006", dates[-1], ctx)
    assert value.numeric is None


def test_rrg_industry_match_score() -> None:
    """匹配分 = 选中行业暴露占比；暴露含行业 A 与 B。"""
    dates = _dates(5)
    selections = {d: {"801010": 1.0, "801030": 1.0} for d in dates}
    exposures = {"000300": {d: {"801010": 0.5, "801030": 0.25, "801080": 0.25} for d in dates}}
    ctx = FactorContext(
        index_bars={},
        panels={
            "industry_selection": selections,
            "index_industry_exposure": exposures,
        },
    )
    computer = RRGIndustryMatchComputer()
    value = computer.compute("000300", dates[0], ctx)
    assert value.numeric is not None
    assert value.numeric == 75.0
    assert value.payload["selected_industries"] == ["801010", "801030"]
    assert value.payload["exposure_industries"] == ["801010", "801030", "801080"]


def test_rrg_industry_match_unmapped_member_stays_in_denominator() -> None:
    """未映射行业成分不能命中，但必须保留在匹配分母。"""
    trade_date = _dates(1)[0]
    ctx = FactorContext(
        index_bars={},
        panels={
            "industry_selection": {trade_date: {"801010": 1.0}},
            "index_industry_exposure": {
                "000300": {trade_date: {"801010": 0.5, "__unmapped__": 0.5}}
            },
            "index_industry_exposure_meta": {
                "000300": {
                    trade_date: {
                        "member_count": 2,
                        "mapped_member_count": 1,
                        "unmapped_member_count": 1,
                        "industry_coverage": 0.5,
                        "weighting_mode": "equal",
                    }
                }
            },
        },
    )

    value = RRGIndustryMatchComputer().compute("000300", trade_date, ctx)

    assert value.numeric == 50.0
    assert value.payload["unmapped_member_count"] == 1
    assert value.payload["industry_coverage"] == 0.5


def test_rrg_industry_match_missing_exposure_none() -> None:
    """指数缺少行业暴露数据时返回 None。"""
    dates = _dates(5)
    ctx = FactorContext(
        index_bars={},
        panels={
            "industry_selection": {d: {"801010": 1.0} for d in dates},
            "index_industry_exposure": {},
        },
    )
    value = RRGIndustryMatchComputer().compute("000300", dates[0], ctx)
    assert value.numeric is None
    assert value.payload["missing_reason"] == "exposure_missing"


def test_rrg_selection_builds_diffusion_panel() -> None:
    """默认 diffusion_rrg 选择必须要求服务层计算扩散面板。"""
    trade_date = date(2024, 1, 2)
    timestamp = pd.Timestamp(trade_date)
    panel = {
        "rs_ratio": pd.DataFrame({"801010": [110.0]}, index=[timestamp]),
        "rs_momentum": pd.DataFrame({"801010": [110.0]}, index=[timestamp]),
        "quadrant": pd.DataFrame({"801010": [1.0]}, index=[timestamp]),
        "diffusion": pd.DataFrame({"801010": [0.9]}, index=[timestamp]),
        "industry_codes": ["801010"],
        "trading_dates": [trade_date],
    }
    service = IndexFactorPanelService(MagicMock())
    with patch(
        "quant_etf_api.services.industry_factor_service.IndustryFactorService.build_panels",
        return_value=panel,
    ) as build_panels:
        selected = service._build_industry_selection_from_source([trade_date])

    build_panels.assert_called_once_with(
        start=trade_date,
        end=trade_date,
        need_diffusion=True,
    )
    assert selected == {trade_date: {"801010": 1.0}}


def test_rrg_selection_reuses_process_cache() -> None:
    """同一进程内相同交易日的 RRG 行业选择只构建一次面板。"""
    trade_date = date(2099, 1, 2)
    timestamp = pd.Timestamp(trade_date)
    panel = {
        "rs_ratio": pd.DataFrame({"801010": [110.0]}, index=[timestamp]),
        "rs_momentum": pd.DataFrame({"801010": [110.0]}, index=[timestamp]),
        "quadrant": pd.DataFrame({"801010": [1.0]}, index=[timestamp]),
        "diffusion": pd.DataFrame({"801010": [0.9]}, index=[timestamp]),
        "industry_codes": ["801010"],
        "trading_dates": [trade_date],
    }
    _INDUSTRY_SELECTION_CACHE.pop(trade_date, None)
    with patch(
        "quant_etf_api.services.industry_factor_service.IndustryFactorService.build_panels",
        return_value=panel,
    ) as build_panels:
        first = IndexFactorPanelService(MagicMock())._build_industry_selection_from_source(
            [trade_date]
        )
        second = IndexFactorPanelService(MagicMock())._build_industry_selection_from_source(
            [trade_date]
        )

    build_panels.assert_called_once()
    assert first == second == {trade_date: {"801010": 1.0}}


def _reference_raw_ratio(
    members: list[dict[str, Any]],
    closes: dict[str, dict[date, float]],
    dates: list[date],
    row: int,
    window: int,
) -> float | None:
    """逐成分逐日求均线的参照实现（向量化实现必须与之逐位一致）。"""
    if row + 1 < window:
        return None
    ma_dates = dates[row + 1 - window : row + 1]
    use_weight = all(m.get("weight") is not None and float(m["weight"]) >= 0 for m in members)
    valid_weight = 0.0
    bullish_weight = 0.0
    for member in members:
        series = closes.get(member["stock_code"])
        if not series:
            continue
        latest = series.get(dates[row])
        history = [series.get(day) for day in ma_dates]
        if latest is None or any(close is None for close in history):
            continue
        weight = float(member["weight"]) if use_weight else 1.0
        valid_weight += weight
        if latest > sum(history) / window:
            bullish_weight += weight
    return bullish_weight / valid_weight if valid_weight > 0 else None


@pytest.mark.parametrize("weighted", [True, False])
def test_index_diffusion_vectorized_matches_reference(weighted: bool) -> None:
    """随机缺口、成分切换、无收盘成分与停牌平价下，原始占比与参照实现逐位一致。"""
    rng = random.Random(7)
    dates = _dates(240)
    codes = [f"s{i:02d}" for i in range(30)]
    closes: dict[str, dict[date, float]] = {}
    for code in codes[:-2]:  # 最后两只股票没有任何收盘
        price = rng.uniform(5, 50)
        series: dict[date, float] = {}
        for day in dates:
            price *= 1 + rng.gauss(0, 0.02)
            series[day] = round(price, 2)
        closes[code] = series
    for code in codes[:5]:  # 随机停牌缺口
        for day in rng.sample(dates, 15):
            closes[code].pop(day, None)
    flat = {day: 12.34 for day in dates}  # 长期平价：收盘恰等于均线，不算站上
    closes[codes[5]] = flat

    def _members(pool: list[str]) -> list[dict[str, Any]]:
        return [
            {"stock_code": code, "weight": rng.uniform(0.1, 3.0) if weighted else None}
            for code in pool
        ]

    first, second = _members(codes[:20]), _members(codes[8:])
    membership = {"000300": {d: (first if i < 180 else second) for i, d in enumerate(dates)}}
    ctx = FactorContext(
        index_bars={},
        panels={
            "calculation_dates": dates,
            "index_membership": membership,
            "stock_closes": _close_panel(dates, closes),
        },
    )

    result = IndexDiffusionRatioComputer().compute_batch("000300", dates, ctx)

    for row, day in enumerate(dates):
        expected = _reference_raw_ratio(membership["000300"][day], closes, dates, row, 160)
        assert result[day].payload["raw_ratio"] == expected


def test_index_diffusion_trend_state_shared_across_indexes() -> None:
    """同一面板逐指数调用时均线状态只算一次；换面板后重新计算。"""
    dates = _dates(200)
    closes = {"stock_a": _closes_series(10.0, 0.1, len(dates))}
    members = [{"stock_code": "stock_a"}]
    panels = {
        "calculation_dates": dates,
        "index_membership": {
            "A": dict.fromkeys(dates, members),
            "B": dict.fromkeys(dates, members),
        },
        "stock_closes": _close_panel(dates, closes),
    }
    computer = IndexDiffusionRatioComputer()
    module = "quant_etf_api.factors.builtins.index_panel_factors._trend_states"
    with patch(module, wraps=index_panel_module._trend_states) as states:
        computer.compute_batch("A", dates, FactorContext(index_bars={}, panels=panels))
        computer.compute_batch("B", dates, FactorContext(index_bars={}, panels=panels))
        assert states.call_count == 1
        other = {**panels, "stock_closes": _close_panel(dates, closes)}
        computer.compute_batch("A", dates, FactorContext(index_bars={}, panels=other))
        assert states.call_count == 2


def test_panel_stock_closes_matrix_limited_to_axis() -> None:
    """收盘面板只按面板轴读取，装配为 float64 矩阵，缺失为 NaN。"""
    dates = _dates(3)
    membership = {"000300": {d: [{"stock_code": "B"}, {"stock_code": "A"}] for d in dates}}
    repo = MagicMock()
    repo.find_close_rows.return_value = [
        (dates[0], "A", 10.5),
        (dates[1], "B", 20.25),
        (dates[2], "A", None),
    ]
    with patch(
        "quant_etf_api.services.index_factor_panel_service.StockDailyCloseRepository",
        return_value=repo,
    ):
        panel = IndexFactorPanelService(MagicMock())._build_stock_closes(membership, dates)

    repo.find_close_rows.assert_called_once_with(dates[0], dates[-1], ["A", "B"])
    assert panel["stock_index"] == {"A": 0, "B": 1}
    assert panel["values"].dtype == np.float64
    assert panel["values"][0, 0] == 10.5
    assert panel["values"][1, 1] == 20.25
    assert np.isnan(panel["values"][2, 0])


def test_panel_membership_forward_applies_events_from_projected_rows() -> None:
    """成分按不晚于交易日的最后一个起点前向沿用，同起点多行按股票去重。"""
    dates = _dates(5, start=date(2024, 3, 1))
    repo = MagicMock()
    repo.find_panel_rows.return_value = [
        ("000300", "A", 0.6, date(2024, 2, 1), "pit"),
        ("000300", "B", 0.4, date(2024, 2, 1), "pit"),
        ("000300", "A", 0.5, date(2024, 3, 3), "pit"),
        ("000300", "A", 0.7, date(2024, 3, 3), "current_snapshot"),
        ("000300", "C", 0.3, date(2024, 3, 3), "current_snapshot"),
        ("000905", "D", None, date(2024, 3, 4), "pit"),
    ]
    with patch(
        "quant_etf_api.services.index_factor_panel_service.IndexMemberEventRepository",
        return_value=repo,
    ):
        membership = IndexFactorPanelService(MagicMock())._build_membership(
            ["000300", "000905", "399006"], dates
        )

    repo.find_panel_rows.assert_called_once_with(
        ["000300", "000905", "399006"], dates[0], dates[-1]
    )
    early = membership["000300"][date(2024, 3, 2)]
    late = membership["000300"][date(2024, 3, 5)]
    assert {(m["stock_code"], m["weight"]) for m in early} == {("A", 0.6), ("B", 0.4)}
    assert {(m["stock_code"], m["weight"]) for m in late} == {("A", 0.7), ("C", 0.3)}
    # 同一生效区间的成员列表在各交易日共享
    assert membership["000300"][date(2024, 3, 3)] is late
    assert sorted(membership["000905"]) == [date(2024, 3, 4), date(2024, 3, 5)]
    assert membership["399006"] == {}
