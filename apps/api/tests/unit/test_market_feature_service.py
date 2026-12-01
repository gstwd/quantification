"""市场特征序列的时点隔离测试。"""

from __future__ import annotations

from datetime import date, timedelta
from unittest.mock import MagicMock

import pytest

from quant_etf_api.domain.research.daily_report import (
    build_sentiment_observations,
    calculate_sentiment,
)
from quant_etf_api.factors.catalog import build_default_registry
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
    features = service.load_market_rows(stats[0]["trade_date"], stats[-1]["trade_date"])

    observations = build_sentiment_observations(stats, limit_map, pcr_map)
    target_date = stats[30]["trade_date"]
    historical = [item for item in observations if item.trade_date <= target_date]
    expected = calculate_sentiment(historical, target_date).score
    assert features[target_date]["market.sentiment_score"] == pytest.approx(expected)


def test_market_feature_hash_ignores_float_aggregate_noise() -> None:
    """市场汇总浮点末位噪声不能改变预测特征哈希。"""

    def build_hash(turnover: float, main_net: float) -> tuple[str, float, float]:
        """用给定浮点尾差构建市场特征。"""
        day = date(2026, 11, 27)
        daily_repo = MagicMock()
        daily_repo.stock_market_daily.return_value = [
            {
                "trade_date": day,
                "total": 5000,
                "advances": 4500,
                "turnover_billion": turnover,
                "median_change_pct": 2.5,
            }
        ]
        daily_repo.limit_daily.return_value = {day: (100, 1)}
        daily_repo.pcr_daily.return_value = {day: 0.8}
        daily_repo.moneyflow_daily.return_value = [
            {"trade_date": day, "main_net_billion": main_net}
        ]
        daily_repo.market_indicators_range.return_value = {}

        service = object.__new__(MarketFeatureService)
        service._daily_repo = daily_repo
        features = service.load_market_rows(day, day)
        row = features[day]
        return (
            MarketFeatureService.feature_snapshot_hash({"000300": row}),
            float(row["market.turnover_billion"]),
            float(row["market.main_net_inflow_billion"]),
        )

    first = build_hash(19994.84826884749, 1064.1051579999917)
    second = build_hash(19994.84826884753, 1064.105157999997)
    assert first == second
    assert first[1] == 19994.8483
    assert first[2] == 1064.1052


def test_factor_values_keep_same_template_params_distinct(monkeypatch) -> None:
    """同模板不同参数必须使用各自的特征键作为因子实例 ID。"""
    target_date = date(2026, 11, 27)
    refs = [
        {"source": "factor", "key": "sma", "params": {"period": 20}},
        {"source": "factor", "key": "sma", "params": {"period": 60}},
    ]
    key_20 = MarketFeatureService.feature_key(refs[0])
    key_60 = MarketFeatureService.feature_key(refs[1])
    matrix = MagicMock()
    matrix.values = {
        target_date: {
            ("000300", key_20): 100.5,
            ("000300", key_60): 98.0,
        }
    }

    factor_compute = MagicMock()
    factor_compute.compute_matrix.return_value = matrix
    monkeypatch.setattr(
        "quant_etf_api.services.market_feature_service.get_factor_template_registry",
        build_default_registry,
    )

    service = object.__new__(MarketFeatureService)
    service._factor_compute = factor_compute
    result = service._factor_values("000300", [target_date], refs)

    instances = factor_compute.compute_matrix.call_args.args[0]
    assert [instance.instance_id for instance in instances] == [key_20, key_60]
    assert result[key_20][target_date] == 100.5
    assert result[key_60][target_date] == 98.0
