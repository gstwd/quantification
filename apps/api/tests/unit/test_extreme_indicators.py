"""日报极端技术指标的历史分位判定与事实块接入测试。"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from quant_etf_api.domain.research.extreme_indicators import (
    MIN_HISTORY_DAYS,
    ExtremeIndicatorSpec,
    detect_extremes,
    up_down_streaks,
)
from quant_etf_api.schemas.daily_report import DailyReportExtremeIndicator, DailyReportFacts
from quant_etf_api.services.daily_report_service import DailyReportService

_SPEC = ExtremeIndicatorSpec("x", "测试指标", "f.x", "")
_START = date(2000, 1, 1)


def _series(values: list[float | None]) -> tuple[list[date], list[dict[str, float | None]]]:
    """把取值序列包装成按日递增的特征行。"""
    dates = [_START + timedelta(days=idx) for idx in range(len(values))]
    return dates, [{"f.x": value} for value in values]


def _history(n: int = 1000) -> list[float | None]:
    """返回 0..n-1 的均匀历史样本。"""
    return [float(idx % 1000) for idx in range(n)]


class TestUpDownStreaks:
    """连涨连跌天数。"""

    def test_flat_day_breaks_streak(self) -> None:
        """平盘中断计数，方向反转从 ±1 重新计。"""
        assert up_down_streaks([10, 11, 12, 12, 11, 10, 11]) == [0, 1, 2, 0, -1, -2, 1]


class TestDetectExtremes:
    """历史尾部判定。"""

    @pytest.mark.parametrize(
        ("current", "side", "level"),
        [
            (999.5, "high", "extreme"),
            (965.0, "high", "notable"),
            (-1.0, "low", "extreme"),
            (30.0, "low", "notable"),
        ],
    )
    def test_tail_levels(self, current: float, side: str, level: str) -> None:
        """尾部占比 ≤1% 记 extreme，≤5% 记 notable。"""
        dates, rows = _series(_history() + [current])
        [reading] = detect_extremes(dates, rows, (_SPEC,), _START)
        assert reading.side == side
        assert reading.level == level

    def test_middle_value_not_reported(self) -> None:
        """处在历史中段的值不提示。"""
        dates, rows = _series(_history() + [500.0])
        assert detect_extremes(dates, rows, (_SPEC,), _START) == []

    def test_rank_streak_and_previous_episode(self) -> None:
        """排名按严格更极端计数；连续天数与上一次出现用同一门槛逐日判定。"""
        values = _history() + [998.0, 10.0, 997.0, 999.0]
        dates, rows = _series(values)
        [reading] = detect_extremes(dates, rows, (_SPEC,), _START)
        # 历史中严格大于 999 的值不存在
        assert reading.rank == 1
        assert reading.streak_days == 2
        assert reading.previous_date == dates[1000]

    def test_side_restriction(self) -> None:
        """只允许低侧的指标在高侧尾部不提示。"""
        spec = ExtremeIndicatorSpec("x", "测试指标", "f.x", "%", ("low",))
        dates, rows = _series(_history() + [999.5])
        assert detect_extremes(dates, rows, (spec,), _START) == []

    def test_report_day_missing_value_skipped(self) -> None:
        """报告日取值缺失时不用更早的值冒充当日。"""
        dates, rows = _series(_history() + [999.5, None])
        assert detect_extremes(dates, rows, (_SPEC,), _START) == []

    def test_short_history_skipped(self) -> None:
        """历史样本不足时不判定。"""
        dates, rows = _series(_history(MIN_HISTORY_DAYS - 1) + [999.5])
        assert detect_extremes(dates, rows, (_SPEC,), _START) == []

    def test_sample_start_excludes_earlier_days(self) -> None:
        """样本起点之前的极端值不进入历史。"""
        dates, rows = _series([5000.0] * 10 + _history() + [999.5])
        [reading] = detect_extremes(dates, rows, (_SPEC,), dates[10])
        assert reading.rank == 1
        assert reading.sample_start == dates[10]

    @pytest.mark.parametrize(
        ("unit", "value", "expected"),
        [("天", 3.0, "连涨 3 天"), ("天", -4.0, "连跌 4 天"), ("%", 2.5, "+2.50%")],
    )
    def test_display_value(self, unit: str, value: float, expected: str) -> None:
        """展示值按单位格式化。"""
        spec = ExtremeIndicatorSpec("x", "测试指标", "f.x", unit)
        dates, rows = _series([0.0] * 1000 + [value])
        [reading] = detect_extremes(dates, rows, (spec,), _START)
        assert reading.display_value == expected


class TestExtremeFacts:
    """事实块接入。"""

    def test_facts_default_empty(self) -> None:
        """存量日报没有极端指标字段时取空列表。"""
        assert "extreme_indicators" in DailyReportFacts.model_fields
        assert DailyReportFacts.model_fields["extreme_indicators"].default_factory is list

    def test_missing_report_day_bar_warns(self) -> None:
        """监测指数缺少报告日行情时给出警告，不输出指标。"""
        service = DailyReportService(MagicMock())
        service._repo = MagicMock()
        service._repo.index_names.return_value = {"000001": "上证指数"}
        report_date = date(2026, 11, 30)
        with patch(
            "quant_etf_api.services.daily_report_service.MarketFeatureService.build_feature_series",
            return_value=([date(2026, 11, 27)], [{}], [3600.0]),
        ):
            items, warnings = service._extreme_indicators(report_date)
        assert items == []
        assert warnings == ["上证指数缺少 2026-11-30 行情，极端指标未判定"]

    def test_readings_mapped_to_facts(self) -> None:
        """判定结果映射为可通过 schema 校验的事实项，连涨连跌由收盘价现算。"""
        service = DailyReportService(MagicMock())
        service._repo = MagicMock()
        service._repo.index_names.return_value = {"000001": "上证指数"}
        n = 600
        dates = [date(2020, 1, 1) + timedelta(days=idx) for idx in range(n)]
        closes = [100.0 + (idx % 2) for idx in range(n - 6)] + [100.0 + k for k in range(6)]
        rows: list[dict[str, Any]] = [{} for _ in range(n)]
        with patch(
            "quant_etf_api.services.daily_report_service.MarketFeatureService.build_feature_series",
            return_value=(dates, rows, closes),
        ):
            items, warnings = service._extreme_indicators(dates[-1])
        assert warnings == []
        [item] = items
        assert item["key"] == "up_down_streak"
        assert item["display_value"] == "连涨 5 天"
        parsed = DailyReportExtremeIndicator.model_validate(item)
        assert parsed.level == "extreme"
        assert parsed.index_name == "上证指数"
