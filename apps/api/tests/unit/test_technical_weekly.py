"""日线聚合周线的口径测试。"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from quant_etf_api.domain.technical.weekly import DailyBarInput, aggregate_weekly


def _bar(day: date, close: float, **updates: object) -> DailyBarInput:
    fields: dict = {
        "trade_date": day,
        "open": close - 1,
        "high": close + 2,
        "low": close - 3,
        "close": close,
        "turnover": 1e11,
    }
    fields.update(updates)
    return DailyBarInput(**fields)


def _weekdays(start: date, count: int) -> list[date]:
    days: list[date] = []
    current = start
    while len(days) < count:
        if current.weekday() < 5:
            days.append(current)
        current += timedelta(days=1)
    return days


class TestAggregateWeekly:
    """ISO 自然周聚合、跨年周、缺失字段与周均线。"""

    def test_groups_by_iso_week(self) -> None:
        # 2026-11-30（周一）至 2026-12-04（周五），再加下周一
        days = _weekdays(date(2026, 11, 30), 6)
        bars = [_bar(day, 100.0 + index) for index, day in enumerate(days)]
        bars[2] = _bar(days[2], 102.0, high=120.0, low=90.0)
        weeks = aggregate_weekly(bars, 10)
        assert [item["week_end"] for item in weeks] == ["2026-12-04", "2026-12-07"]
        first = weeks[0]
        assert first["trading_days"] == 5
        assert first["open"] == 99.0
        assert first["high"] == 120.0
        assert first["low"] == 90.0
        assert first["close"] == 104.0
        assert first["turnover_billion"] == 5000.0
        assert weeks[1]["trading_days"] == 1

    def test_cross_year_week_stays_together(self) -> None:
        # 2026-12-31（周四）与 2027-01-01（周五）同属 ISO 2026 年第 53 周
        bars = [_bar(date(2026, 12, 31), 100.0), _bar(date(2027, 1, 1), 101.0)]
        weeks = aggregate_weekly(bars, 5)
        assert len(weeks) == 1
        assert weeks[0]["week_end"] == "2027-01-01"

    def test_missing_fields(self) -> None:
        days = _weekdays(date(2026, 11, 30), 2)
        bars = [
            _bar(days[0], 100.0, open=None, high=None, low=None),
            _bar(days[1], 101.0, turnover=None),
        ]
        week = aggregate_weekly(bars, 1)[0]
        assert week["open"] == 100.0
        assert week["low"] == 98.0
        assert week["turnover_billion"] is None

    def test_moving_averages_and_count(self) -> None:
        days = _weekdays(date(2025, 1, 6), 5 * 45)
        bars = [_bar(day, float(index // 5)) for index, day in enumerate(days)]
        weeks = aggregate_weekly(bars, 30)
        assert len(weeks) == 30
        last = weeks[-1]
        assert last["close"] == 44.0
        assert last["ma10"] == pytest.approx(sum(range(35, 45)) / 10)
        assert last["ma40"] == pytest.approx(sum(range(5, 45)) / 40)
        assert aggregate_weekly(bars[: 5 * 9], 9)[-1]["ma10"] is None

    def test_rejects_non_positive_count(self) -> None:
        with pytest.raises(ValueError):
            aggregate_weekly([], 0)
