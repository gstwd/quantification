"""市场特征序列的时点隔离测试。"""

from __future__ import annotations

from datetime import date, timedelta
from unittest.mock import MagicMock

import pytest

from quant_etf_api.domain.research.daily_report import (
    build_sentiment_observations,
    calculate_sentiment,
)
from quant_etf_api.services.market_feature_service import MarketFeatureService


def test_sentiment_score_only_uses_history_through_target_date() -> None:
    """目标日情绪分只能使用当日及之前的历史观测。"""
    start = date(2024, 1, 1)
    stats = []
    limit_map: dict[date, tuple[int, int]] = {}
    pcr_map: dict[date, float] = {}
    for index in range(300):
        day = start + timedelta(days=index)
        stats.append(
            {
                "trade_date": day,
                "total": 5000,
                "advances": 2400 + index % 200,
                "turnover_billion": 10000.0 + index,
                "median_change_pct": (index % 9) - 4,
            }
        )
        limit_map[day] = (50 + index % 20, 10)
        pcr_map[day] = 0.8 + index / 1000

    daily_repo = MagicMock()
    daily_repo.stock_market_daily.return_value = stats
    daily_repo.limit_daily.return_value = limit_map
    daily_repo.pcr_daily.return_value = pcr_map
    daily_repo.moneyflow_daily.return_value = []
    daily_repo.market_indicators_range.return_value = {}

    service = object.__new__(MarketFeatureService)
    service._daily_repo = daily_repo
    features = service._market_features(stats[0]["trade_date"], stats[-1]["trade_date"])

    observations = build_sentiment_observations(stats, limit_map, pcr_map)
    target_date = stats[30]["trade_date"]
    historical = [item for item in observations if item.trade_date <= target_date]
    expected = calculate_sentiment(historical, target_date).score
    assert features[target_date]["market.sentiment_score"] == pytest.approx(expected)
