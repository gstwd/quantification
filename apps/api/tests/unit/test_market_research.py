"""个人市场预测与经验卡的纯规则和接口契约测试。"""

from __future__ import annotations

from datetime import date
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from quant_etf_api.domain.research.campaign import check_command_allowed
from quant_etf_api.domain.research.market_experience import (
    ExperienceCondition,
    ExperienceCaseResult,
    ExperienceOutcome,
    ExperienceTrigger,
    PromotionThresholds,
    assess_promotion,
    condition_matches,
    evaluate_trigger_series,
    outcome_matches,
    outcome_value,
    select_independent_events,
    summarize_evidence,
    wilson_interval,
)
from quant_etf_api.domain.research.market_forecast import (
    ExperienceAdjustment,
    next_revision_action,
    resolve_forecast_outcome,
    return_metrics,
    validate_experience_adjustments,
    validate_horizon_scenarios,
)
from quant_etf_api.main import app
from quant_etf_api.schemas.market_research import (
    ExperienceCardDraft,
    ExperienceEvidence,
    ExperienceRuleV1,
    MarketForecastContext,
    MarketForecastContent,
)
from quant_etf_api.services.market_experience_service import MarketExperienceService
from quant_etf_api.services.market_forecast_service import MarketForecastService


def _forecast_content_payload() -> dict:
    """构造可通过上下文校验的最小四周期预测。"""
    horizon_dates = {
        "next_day": ("2026-11-30", "2026-11-30"),
        "next_week": ("2026-11-30", "2026-12-04"),
        "next_month": ("2026-11-30", "2026-12-25"),
        "next_year": ("2026-11-30", "2027-11-26"),
    }
    horizons = []
    for key, (_start, end) in horizon_dates.items():
        horizons.append(
            {
                "key": key,
                "label": key,
                "target_start_date": "2026-11-27",
                "target_end_date": end,
                "primary_index_code": "000300",
                "benchmark_index_code": "000300",
                "expected_return_low_pct": -1,
                "expected_return_high_pct": 2,
                "lookback_label": "回看",
                "direction": "bullish",
                "base_probability_pct": 60,
                "experience_adjustment_pct": 0,
                "direction_probability_pct": 60,
                "conflict_flag": False,
                "headline": "偏多",
                "detail": "测试",
                "confirmation": "成交不缩",
                "scenarios": [
                    {
                        "key": "base",
                        "label": "基准",
                        "probability_pct": 100,
                        "direction": "bullish",
                        "summary": "测试",
                        "expected_path": "测试",
                    }
                ],
                "indicators": [],
                "experience_snapshots": [],
                "invalidations": ["跌破支撑"],
                "resolution_rules": [
                    {
                        "metric": "end_return_pct",
                        "operator": "gt",
                        "threshold": 0,
                        "benchmark_index_code": None,
                    }
                ],
                "revision_action": "initiated",
                "chain_id": f"chain-{key}",
                "previous_horizon_id": None,
            }
        )
    return {
        "schema_version": "market_forecast_v1",
        "forecast_id": "mf_test",
        "as_of_trade_date": "2026-11-27",
        "generated_at": "2026-11-27T10:00:00+00:00",
        "data_cutoff": "2026-11-27 收盘",
        "readiness_status": "ready",
        "daily_report_id": "report-1",
        "fact_snapshot_hash": "fact-1",
        "feature_snapshot_hash": "feature-1",
        "experience_library_hash": "library-1",
        "verdict_title": "测试",
        "verdict": "测试",
        "horizons": horizons,
        "revisions": [],
        "expected_ranges": [],
        "allocation_view": {
            "stance": "light",
            "stance_label": "轻仓",
            "explanation": "测试",
            "preferred_asset": "broad_index",
            "asset_note": "宽基",
            "risk_note": "测试",
        },
        "index_assessments": [],
        "stock_research_boundary": "不研究个股",
        "warnings": [],
    }


class TestExperienceRules:
    """经验规则触发、独立事件和结果判断。"""

    def test_missing_feature_never_matches(self) -> None:
        """缺失特征不能把条件误判为成立。"""
        condition = ExperienceCondition("market.sentiment_score", "lt", 20)
        assert condition_matches(condition, None) is False

    def test_trigger_requires_minimum_days(self) -> None:
        """回看窗口内必须达到最少命中天数。"""
        trigger = ExperienceTrigger(
            logic="all",
            lookback_days=3,
            minimum_days=2,
            conditions=(ExperienceCondition("market.sentiment_score", "lt", 20),),
        )
        flags = evaluate_trigger_series(
            [
                {"market.sentiment_score": 15},
                {"market.sentiment_score": 18},
                {"market.sentiment_score": 30},
            ],
            trigger,
        )
        assert flags == [False, True, True]

    def test_independent_events_apply_cooldown(self) -> None:
        """连续触发只能算一个事件。"""
        dates = [date(2026, 1, index + 1) for index in range(8)]
        indexes = select_independent_events(
            dates, [True, True, False, True, False, False, True, True], cooldown_days=3
        )
        assert indexes == [0, 3, 6]

    def test_outcome_metrics(self) -> None:
        """结果指标区分期末、极值和回撤。"""
        closes = [100.0, 102.0, 98.0, 103.0, 101.0, 101.0]
        outcome = ExperienceOutcome(
            horizon_key="next_week",
            horizon_days=5,
            metric="end_return_pct",
            operator="gte",
            threshold=1.0,
        )
        value = outcome_value(closes, 0, outcome)
        assert value == pytest.approx(1.0)
        assert outcome_matches(value, outcome) is True

    def test_wilson_interval_and_promotion_gate(self) -> None:
        """样本不足时不能晋升候选。"""
        low, high = wilson_interval(6, 9)
        assert 0 <= low < high <= 100
        evidence = summarize_evidence(
            [
                ExperienceCaseResult(
                    occurrence_date=date(2020, 1, index + 1),
                    horizon_key="next_week",
                    segment="discovery",
                    outcome_status="hit",
                    trigger_values={},
                )
                for index in range(6)
            ],
            baseline_rate_pct=50,
        )
        result = assess_promotion(
            current="observing",
            evidence=evidence,
            thresholds=PromotionThresholds(
                candidate_min_cases=20,
                candidate_min_holdout_cases=8,
            ),
        )
        assert result.eligible is False

    def test_service_analyze_uses_domain_trigger_evaluator(self) -> None:
        """经验卡分析服务应调用领域层触发判断。"""
        dates = [date(2020, 1, day) for day in range(1, 11)]
        closes = [100.0 + index for index in range(len(dates))]
        feature_service = MagicMock()
        feature_service.feature_key.return_value = "index.close"
        feature_service.build_feature_series.return_value = (
            dates,
            [{"index.close": 120.0} for _ in dates],
            closes,
        )
        service = MarketExperienceService(MagicMock())
        service._features = feature_service
        service._benchmark_closes = MagicMock(return_value={})
        rule = ExperienceRuleV1.model_validate(
            {
                "index_code": "000300",
                "trigger": {
                    "logic": "all",
                    "lookback_days": 1,
                    "minimum_days": 1,
                    "conditions": [
                        {
                            "feature": {
                                "source": "index",
                                "key": "close",
                                "params": {},
                            },
                            "operator": "gte",
                            "threshold": 100,
                        }
                    ],
                },
                "outcomes": [
                    {
                        "horizon_key": "next_week",
                        "horizon_days": 5,
                        "metric": "end_return_pct",
                        "operator": "gte",
                        "threshold": 2,
                        "benchmark_index_code": None,
                    }
                ],
                "cooldown_days": 5,
            }
        )

        result = service.analyze(rule, start_date=dates[0], end_date=dates[-1])

        assert result.supported is True
        assert result.evidence.independent_cases == 1


class TestForecastRules:
    """预测概率、经验权重与判断链规则。"""

    def test_scenario_probability_sum(self) -> None:
        """互斥情景必须合计100%。"""
        validate_horizon_scenarios([50, 30, 20])
        with pytest.raises(ValueError, match="合计100"):
            validate_horizon_scenarios([50, 30])

    def test_observing_experience_has_zero_weight(self) -> None:
        """观察中经验不能影响预测。"""
        with pytest.raises(ValueError, match="权重必须为0"):
            validate_experience_adjustments(
                [
                    ExperienceAdjustment(
                        experience_id="exp_1",
                        maturity="observing",
                        triggered=True,
                        horizon_matches=True,
                        adjustment_pct=3,
                    )
                ]
            )

    def test_candidate_and_total_caps(self) -> None:
        """候选单卡和周期总调整均受上限约束。"""
        with pytest.raises(ValueError, match="超过 candidate 上限"):
            validate_experience_adjustments(
                [
                    ExperienceAdjustment(
                        experience_id="exp_1",
                        maturity="candidate",
                        triggered=True,
                        horizon_matches=True,
                        adjustment_pct=6,
                    )
                ]
            )
        with pytest.raises(ValueError, match="总上限"):
            validate_experience_adjustments(
                [
                    ExperienceAdjustment(
                        experience_id=f"exp_{index}",
                        maturity="validated",
                        triggered=True,
                        horizon_matches=True,
                        adjustment_pct=10,
                    )
                    for index in range(3)
                ]
            )

    def test_revision_action(self) -> None:
        """首条判断重建，推翻后也重建。"""
        assert (
            next_revision_action(has_previous=False, invalidated=False, thesis_changed=True)
            == "initiated"
        )
        assert (
            next_revision_action(has_previous=True, invalidated=True, thesis_changed=False)
            == "initiated"
        )
        assert (
            next_revision_action(has_previous=True, invalidated=False, thesis_changed=True)
            == "adjusted"
        )

    def test_resolve_direction_and_brier(self) -> None:
        """方向结算与Brier分数可复现。"""
        metrics = return_metrics(
            [100.0, 101.0, 102.0],
            start_index=0,
            horizon_days=2,
        )
        outcome = resolve_forecast_outcome(
            direction="bullish",
            direction_probability_pct=70,
            expected_return_low_pct=0,
            expected_return_high_pct=3,
            metrics=metrics,
            invalidated=False,
        )
        assert outcome.result_status == "hit"
        assert outcome.direction_hit is True
        assert outcome.range_hit is True
        assert outcome.brier_score == pytest.approx(0.09)


class TestSchemasAndApi:
    """预测 schema 与只读 API 契约。"""

    def test_experience_draft_only_observing(self) -> None:
        """新经验卡只能以观察状态创建。"""
        with pytest.raises(ValidationError):
            ExperienceCardDraft.model_validate(
                {
                    "title": "测试",
                    "maturity": "candidate",
                    "horizons": ["next_week"],
                    "scope": ["A股整体"],
                    "horizon": "未来一周",
                    "raw_insight": "测试",
                    "current_rule": "测试",
                    "outcome_definition": "测试",
                    "historical_logic": "测试",
                    "change_summary": "测试",
                }
            )

    def test_forecast_requires_exactly_four_horizons(self) -> None:
        """完整预测必须覆盖日周月年。"""
        with pytest.raises((ValidationError, ValueError)):
            MarketForecastContent.model_validate({"horizons": []})

    def test_readonly_routes_registered(self) -> None:
        """新接口只暴露GET。"""
        paths = app.openapi()["paths"]
        assert set(paths["/api/market-forecasts"]) == {"get"}
        assert set(paths["/api/market-forecasts/{as_of_trade_date}"]) == {"get"}
        assert set(paths["/api/market-forecasts/{as_of_trade_date}/history"]) == {"get"}
        assert set(paths["/api/experience-cards"]) == {"get"}
        assert set(paths["/api/experience-cards/{experience_id}"]) == {"get"}

    def test_campaign_mode_rejects_personal_research_commands(self) -> None:
        """策略研究战役不能生成个人预测或修改经验卡。"""
        assert check_command_allowed("experience-card", "publish", {}) is not None
        assert check_command_allowed("personal-forecast", "publish", {}) is not None

    def test_service_rejects_stale_feature_hash(self) -> None:
        """发布校验必须拒绝过期特征快照。"""
        content = MarketForecastContent.model_validate(_forecast_content_payload())
        service = MarketForecastService(MagicMock())
        service.context = MagicMock(  # type: ignore[method-assign]
            return_value=MarketForecastContext(
                as_of_trade_date=date(2026, 11, 27),
                next_trade_date=date(2026, 11, 30),
                target_end_dates={
                    "next_day": date(2026, 11, 30),
                    "next_week": date(2026, 12, 4),
                    "next_month": date(2026, 12, 25),
                    "next_year": date(2027, 11, 26),
                },
                daily_report_id="report-1",
                daily_report_revision_no=1,
                fact_snapshot_hash="fact-1",
                readiness_status="ready",
                data_cutoff="2026-11-27 收盘",
                feature_snapshot_hash="stale-feature",
                experience_library_hash="library-1",
                features={},
                experience_cards=[],
                experience_evaluations=[],
                prior_horizons=[],
                warnings=[],
            )
        )
        with pytest.raises(ValueError, match="特征快照已过期"):
            service.validate_content(content)

    def test_publish_flushes_run_before_horizons(self) -> None:
        """预测运行必须先于周期记录写入数据库。"""
        content = MarketForecastContent.model_validate(_forecast_content_payload())
        events: list[str] = []
        repo = MagicMock()
        repo.latest_published.return_value = None
        repo.next_revision.return_value = 1
        repo.add_run.side_effect = lambda _row: events.append("run")
        repo.flush.side_effect = lambda: events.append("flush")
        repo.add_horizon.side_effect = lambda _row: events.append("horizon")

        service = MarketForecastService(MagicMock())
        service.validate_content = MagicMock()  # type: ignore[method-assign]
        service.get_forecast = MagicMock(return_value=object())  # type: ignore[method-assign]
        service._repo = repo
        service._experience_repo = MagicMock()
        service.publish(content)

        assert events[:2] == ["run", "flush"]
        assert events.count("horizon") == 4

    def test_publish_reads_outcome_horizon_key(self) -> None:
        """经验卡发布从结果定义读取正确的周期字段。"""
        draft = ExperienceCardDraft.model_validate(
            {
                "title": "阶段性底部区域形成确认",
                "horizons": ["next_month"],
                "scope": ["沪深300"],
                "horizon": "未来一个月",
                "raw_insight": "测试",
                "current_rule": "测试",
                "rule": {
                    "index_code": "000300",
                    "trigger": {
                        "logic": "all",
                        "lookback_days": 1,
                        "minimum_days": 1,
                        "conditions": [
                            {
                                "feature": {
                                    "source": "index",
                                    "key": "close",
                                    "params": {},
                                },
                                "operator": "gte",
                                "threshold": 100,
                            }
                        ],
                    },
                    "outcomes": [
                        {
                            "horizon_key": "next_month",
                            "horizon_days": 20,
                            "metric": "end_return_pct",
                            "operator": "gte",
                            "threshold": 2,
                            "benchmark_index_code": None,
                        }
                    ],
                    "cooldown_days": 20,
                },
                "outcome_definition": "测试",
                "historical_logic": "测试",
                "change_summary": "测试",
            }
        )
        service = MarketExperienceService(MagicMock())
        service._repo = MagicMock()
        service._repo.get_card.return_value = None
        analysis = MagicMock()
        analysis.evidence = ExperienceEvidence()
        analysis.cases = []
        service.analyze = MagicMock(return_value=analysis)  # type: ignore[method-assign]
        service.get_card = MagicMock(  # type: ignore[method-assign]
            return_value=MagicMock()
        )

        service.publish(draft)

        service._repo.add_version.assert_called_once()
        service._repo.commit.assert_called_once()
