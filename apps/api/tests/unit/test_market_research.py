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
    BaseRateDimension,
    ExperienceAdjustment,
    ResolutionRule,
    ScoredOutcome,
    compute_base_rates,
    evaluate_resolution_rules,
    next_revision_action,
    realized_direction,
    resolve_forecast_outcome,
    return_metrics,
    summarize_scorecard,
    validate_experience_adjustments,
    validate_horizon_scenarios,
)
from quant_etf_api.main import app
from quant_etf_api.schemas.market_research import (
    BaseRateCellView,
    ExperienceCardDraft,
    ExperienceEvidence,
    ExperienceRuleV1,
    HorizonBaseRates,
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
        """方向、规则与各类 Brier 分数可复现。"""
        metrics = return_metrics(
            [100.0, 101.0, 102.0],
            start_index=0,
            horizon_days=2,
        )
        rules = evaluate_resolution_rules(
            [ResolutionRule("end_return_pct", "gt", 0.0)], metrics, {}, None
        )
        outcome = resolve_forecast_outcome(
            horizon_key="next_week",
            direction="bullish",
            direction_probability_pct=70,
            base_probability_pct=60,
            expected_return_low_pct=0,
            expected_return_high_pct=3,
            metrics=metrics,
            rule_results=rules,
            scenarios=[("bullish", 70), ("neutral", 20), ("bearish", 10)],
            reference_probability_pct=55,
            invalidated=False,
        )
        assert outcome.result_status == "hit"
        assert outcome.realized_direction == "bullish"
        assert outcome.direction_hit is True
        assert outcome.rules_hit == "all"
        assert outcome.range_hit is True
        assert outcome.brier_score == pytest.approx(0.09)
        assert outcome.base_brier_score == pytest.approx(0.16)
        assert outcome.climatology_brier_score == pytest.approx(0.2025)
        assert outcome.multiclass_brier_score == pytest.approx(0.09 + 0.04 + 0.01)

    def test_neutral_band_scales_with_horizon(self) -> None:
        """同样 +1% 的期末收益，次日判为上涨，一个月仍判为中性。"""
        assert realized_direction(1.0, "next_day") == "bullish"
        assert realized_direction(1.0, "next_month") == "neutral"
        assert realized_direction(-9.0, "next_year") == "bearish"
        assert realized_direction(1.2, "next_week") == "bullish"
        assert realized_direction(-0.4, "next_day") == "neutral"
        assert realized_direction(2.5, "next_month") == "bullish"

    def test_partial_when_rules_disagree_with_direction(self) -> None:
        """方向命中但结算规则未全中记 partial。"""
        metrics = {"end_return_pct": 2.0, "max_drawdown_pct": -4.0}
        rules = evaluate_resolution_rules(
            [
                ResolutionRule("end_return_pct", "gt", 0.0),
                ResolutionRule("max_drawdown_pct", "gt", -3.0),
            ],
            metrics,
            {},
            None,
        )
        outcome = resolve_forecast_outcome(
            horizon_key="next_week",
            direction="bullish",
            direction_probability_pct=60,
            base_probability_pct=60,
            expected_return_low_pct=None,
            expected_return_high_pct=None,
            metrics=metrics,
            rule_results=rules,
            scenarios=[],
            reference_probability_pct=None,
            invalidated=False,
        )
        assert outcome.rules_hit == "partial"
        assert outcome.result_status == "partial"
        assert outcome.multiclass_brier_score is None

    def test_relative_rule_uses_benchmark_and_missing_data_is_undecided(self) -> None:
        """相对收益规则读取对应基准；基准缺数据时该规则不判定。"""
        results = evaluate_resolution_rules(
            [
                ResolutionRule("relative_return_pct", "gt", 0.0, "000852"),
                ResolutionRule("relative_return_pct", "gt", 0.0),
            ],
            {"end_return_pct": 1.0},
            {"000852": 1.5, "000905": None},
            "000905",
        )
        assert results[0].passed is True
        assert results[1].passed is None

    def test_invalidated_horizon_still_scored(self) -> None:
        """被推翻的周期状态记 invalidated，但方向与分数照常计算。"""
        outcome = resolve_forecast_outcome(
            horizon_key="next_day",
            direction="bullish",
            direction_probability_pct=65,
            base_probability_pct=65,
            expected_return_low_pct=None,
            expected_return_high_pct=None,
            metrics={"end_return_pct": -1.2},
            rule_results=[],
            scenarios=[],
            reference_probability_pct=None,
            invalidated=True,
        )
        assert outcome.result_status == "invalidated"
        assert outcome.direction_hit is False
        assert outcome.brier_score == pytest.approx(0.4225)

    def test_missing_return_is_unscorable(self) -> None:
        """没有期末收益时记 unscorable，不计分。"""
        outcome = resolve_forecast_outcome(
            horizon_key="next_day",
            direction="bearish",
            direction_probability_pct=60,
            base_probability_pct=60,
            expected_return_low_pct=None,
            expected_return_high_pct=None,
            metrics={"end_return_pct": None},
            rule_results=[],
            scenarios=[],
            reference_probability_pct=None,
            invalidated=False,
        )
        assert outcome.result_status == "unscorable"
        assert outcome.brier_score is None

    def test_scorecard_groups_by_caliber_and_computes_gain(self) -> None:
        """成绩单按口径分组，经验增益为基础 Brier 减最终 Brier。"""
        rows = [
            ScoredOutcome("next_day", "forecast_resolution_v1", "hit", True, None, 60, 0.16, None, None, None),
            ScoredOutcome("next_day", "forecast_resolution_v2", "hit", True, "all", 70, 0.09, 0.16, None, None),
            ScoredOutcome("next_day", "forecast_resolution_v2", "miss", False, "none", 70, 0.49, 0.36, None, None),
            ScoredOutcome("next_day", "forecast_resolution_v2", "unscorable", None, None, 70, None, None, None, None),
        ]
        result = summarize_scorecard(rows)
        assert [item["caliber"] for item in result] == [
            "forecast_resolution_v1",
            "forecast_resolution_v2",
        ]
        v2 = result[1]
        assert v2["resolved"] == 3
        assert v2["scored"] == 2
        assert v2["unscorable"] == 1
        assert v2["direction_hit_rate_pct"] == 50.0
        assert v2["experience_gain"] == pytest.approx(((0.16 - 0.09) + (0.36 - 0.49)) / 2)
        assert v2["calibration"] == [
            {
                "low_pct": 70.0,
                "high_pct": 80.0,
                "count": 2,
                "mean_probability_pct": 70.0,
                "hit_rate_pct": 50.0,
            }
        ]


class TestForecastResolveService:
    """结算服务的数据完整性与口径标注。"""

    def _service(self, closes: dict[date, float], as_of_after: list[date]) -> MarketForecastService:
        service = MarketForecastService(MagicMock())
        service._db = MagicMock()
        service._repo = MagicMock()
        service._daily_repo = MagicMock()
        service._bars = MagicMock()
        service._resolve_experience_cases = MagicMock()  # type: ignore[method-assign]
        horizon = MagicMock()
        horizon.horizon_id = "h1"
        horizon.horizon_key = "next_week"
        horizon.target_start_date = date(2026, 11, 23)
        horizon.target_end_date = date(2026, 11, 30)
        horizon.direction = "bullish"
        horizon.direction_probability_pct = 60.0
        horizon.base_probability_pct = 60.0
        horizon.status = "pending"
        horizon.content_json = {
            "primary_index_code": "000300",
            "benchmark_index_code": None,
            "resolution_rules": [
                {"metric": "end_return_pct", "operator": "gt", "threshold": 0}
            ],
            "scenarios": [{"direction": "bullish", "probability_pct": 100}],
        }
        service._repo.list_due_horizons.return_value = [horizon]
        week = [date(2026, 11, d) for d in (24, 25, 26, 27, 30)]

        def future(start: date, count: int) -> list[date]:
            return week[:count] if start == horizon.target_start_date else as_of_after[:count]

        service._daily_repo.future_trading_dates.side_effect = future
        bars = []
        for day, close in closes.items():
            row = MagicMock()
            row.trade_date = day
            row.close_price = close
            bars.append(row)
        service._bars.find_by_code_date_range.return_value = bars
        return service

    def test_waits_when_end_date_bar_missing(self) -> None:
        """截止日行情缺失且未超过宽限期时不结算。"""
        closes = {date(2026, 11, d): 100.0 + d for d in (23, 24, 25, 26, 27)}
        service = self._service(closes, as_of_after=[date(2026, 12, 1)])
        result = service.resolve(date(2026, 12, 1))
        assert result.resolved == []
        assert result.waiting[0].missing_dates == [date(2026, 11, 30)]
        service._repo.add_outcome.assert_not_called()

    def test_unscorable_after_grace_period(self) -> None:
        """宽限期过后仍缺行情记为 unscorable。"""
        closes = {date(2026, 11, d): 100.0 + d for d in (23, 24, 25, 26, 27)}
        after = [date(2026, 12, d) for d in range(1, 11)]
        service = self._service(closes, as_of_after=after)
        result = service.resolve(date(2026, 12, 10))
        assert result.resolved[0].result_status == "unscorable"
        assert result.resolved[0].caliber == "forecast_resolution_v2"

    def test_resolves_with_complete_bars(self) -> None:
        """行情完整时按 v2 口径结算并写入口径标记。"""
        closes = {date(2026, 11, d): 100.0 + d for d in (23, 24, 25, 26, 27, 30)}
        service = self._service(closes, as_of_after=[date(2026, 12, 1)])
        result = service.resolve(date(2026, 12, 1))
        view = result.resolved[0]
        assert view.result_status == "hit"
        assert view.rules_hit == "all"
        written = service._repo.add_outcome.call_args.args[0]
        assert written.metrics_json["resolution_caliber"] == "forecast_resolution_v2"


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
        assert set(paths["/api/market-forecasts/scorecard"]) == {"get"}
        assert set(paths["/api/experience-cards"]) == {"get"}
        assert set(paths["/api/experience-cards/{experience_id}"]) == {"get"}

    def test_campaign_mode_rejects_personal_research_commands(self) -> None:
        """策略研究战役不能生成个人预测或修改经验卡。"""
        assert check_command_allowed("experience-card", "publish", {}) is not None
        assert check_command_allowed("personal-forecast", "publish", {}) is not None
        assert check_command_allowed("personal-forecast", "scorecard", {}) is not None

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


class TestBaseRates:
    """历史基率的无前视与分桶。"""

    def test_only_completed_windows_are_counted(self) -> None:
        """基准日前最后 h 天没有完整结果窗口，不进入样本。"""
        days = [date(2026, 1, d) for d in range(1, 11)]
        closes = [100.0, 101.0, 102.0, 103.0, 104.0, 103.0, 102.0, 101.0, 100.0, 120.0]
        rows = [{"f": float(i)} for i in range(10)]
        result = compute_base_rates(
            days, closes, rows, horizon_key="next_day", current_row=rows[-1], dimensions=[]
        )
        assert result is not None
        assert result.unconditional.samples == 9
        assert result.sample_end == days[8]
        # 最后一天的 +20% 跳升只出现在第 9 个样本的结果中，没有更晚的样本
        assert result.unconditional.rates_pct["bullish"] == pytest.approx(5 / 9 * 100, abs=0.01)

    def test_conditional_bucket_uses_current_state(self) -> None:
        """条件频率只返回当前状态所在的三分位桶。"""
        days = [date(2025, m, d) for m in range(1, 4) for d in range(1, 11)]
        closes = [100.0 + (i % 2) for i in range(len(days))]
        rows = [{"f": float(i)} for i in range(len(days))]
        dimension = BaseRateDimension(name="f", label="F", feature_key="f")
        result = compute_base_rates(
            days,
            closes,
            rows,
            horizon_key="next_day",
            current_row={"f": 100.0},
            dimensions=[dimension],
        )
        assert result is not None
        cell = result.conditional[0]
        assert cell.bucket == "F高"
        assert cell.samples < result.unconditional.samples


def _base_rates_context(rate: float) -> MarketForecastContext:
    cell = BaseRateCellView(
        dimension="unconditional",
        bucket="全部样本",
        samples=2000,
        effective_samples=400.0,
        rates_pct={"bullish": rate, "neutral": 10.0, "bearish": 90.0 - rate},
        wilson_low_pct={"bullish": rate - 3, "neutral": 8.0, "bearish": 30.0},
        wilson_high_pct={"bullish": rate + 3, "neutral": 12.0, "bearish": 40.0},
    )
    return MagicMock(
        base_rates=[
            HorizonBaseRates(
                index_code="000300",
                horizon_key="next_day",
                neutral_band_pct=0.5,
                sample_start=date(2016, 1, 4),
                sample_end=date(2026, 11, 26),
                unconditional=cell,
                conditional=[],
            )
        ]
    )


class TestBaseRateValidation:
    """预测内容引用历史基率的校验。"""

    def _horizon(self, **updates: object) -> MagicMock:
        horizon = MagicMock(
            key="next_day",
            label="下一交易日",
            primary_index_code="000300",
            direction="bullish",
            base_probability_pct=55.0,
            reference_base_rate_pct=52.0,
            base_rate_deviation_note=None,
        )
        for key, value in updates.items():
            setattr(horizon, key, value)
        return horizon

    def test_reference_must_match_context(self) -> None:
        """引用的基率必须原样等于 context 中的同方向无条件频率。"""
        with pytest.raises(ValueError, match="reference_base_rate_pct"):
            MarketForecastService._check_base_rate(
                self._horizon(reference_base_rate_pct=60.0), _base_rates_context(52.0)
            )

    def test_large_deviation_requires_note(self) -> None:
        """偏离超过阈值必须写理由，写了即放行。"""
        context = _base_rates_context(52.0)
        with pytest.raises(ValueError, match="base_rate_deviation_note"):
            MarketForecastService._check_base_rate(
                self._horizon(base_probability_pct=70.0), context
            )
        MarketForecastService._check_base_rate(
            self._horizon(base_probability_pct=70.0, base_rate_deviation_note="放量突破"),
            context,
        )

    def test_index_without_rates_must_leave_reference_empty(self) -> None:
        """主指数没有基率时不能编造引用值。"""
        MarketForecastService._check_base_rate(
            self._horizon(primary_index_code="399006", reference_base_rate_pct=None),
            _base_rates_context(52.0),
        )
        with pytest.raises(ValueError, match="应为空"):
            MarketForecastService._check_base_rate(
                self._horizon(primary_index_code="399006"), _base_rates_context(52.0)
            )


class TestStructuredRules:
    """结构化条件的判定、特征校验与预测推翻。"""

    def test_match_conditions_all_any_and_missing(self) -> None:
        """all/any 逻辑成立；缺失特征按不满足处理。"""
        from quant_etf_api.domain.research.market_experience import match_conditions

        conditions = [
            ExperienceCondition("a", "gt", 1.0),
            ExperienceCondition("b", "lt", 0.0),
        ]
        assert match_conditions(conditions, "all", {"a": 2.0, "b": -1.0}) is True
        assert match_conditions(conditions, "all", {"a": 2.0, "b": None}) is False
        assert match_conditions(conditions, "any", {"a": 2.0, "b": None}) is True

    def test_validate_feature_ref(self) -> None:
        """未知特征键与无法解析的因子被拒绝。"""
        from quant_etf_api.services.market_feature_service import MarketFeatureService

        assert MarketFeatureService.validate_feature_ref({"source": "market", "key": "advance_ratio_pct"}) is None
        assert MarketFeatureService.validate_feature_ref({"source": "index", "key": "nope"})
        assert MarketFeatureService.validate_feature_ref({"source": "factor", "key": "rsi", "params": {"period": 14}}) is None
        assert MarketFeatureService.validate_feature_ref({"source": "factor", "key": "no_such_template"})

    def test_earliest_matching_rule_invalidates_horizon(self) -> None:
        """多条推翻条件取最早成立的一条，周期标为 invalidated 并记录触发值。"""
        from quant_etf_api.services.market_feature_service import RuleDay

        horizon = MagicMock()
        horizon.horizon_id = "h1"
        horizon.target_start_date = date(2026, 11, 23)
        horizon.target_end_date = date(2026, 12, 21)
        horizon.status = "pending"
        index_rule = {
            "conditions": [
                {"feature": {"source": "index", "key": "return_5d"}, "operator": "lt", "threshold": -3}
            ]
        }
        horizon.content_json = {"invalidation_rules": [index_rule, index_rule]}
        service = MarketForecastService(MagicMock())
        service._repo = MagicMock()
        service._repo.list_open_horizons.return_value = [horizon]
        service._features = MagicMock()
        later = [RuleDay(date(2026, 11, 27), True, {"index.return_5d": -4.0})]
        earlier = [
            RuleDay(date(2026, 11, 24), False, {"index.return_5d": -1.0}),
            RuleDay(date(2026, 11, 25), True, {"index.return_5d": -3.5}),
        ]
        service._features.evaluate_rule_days.side_effect = [later, earlier]
        service._apply_invalidations(date(2026, 11, 30))
        assert horizon.status == "invalidated"
        assert horizon.invalidated_on == date(2026, 11, 25)
        assert horizon.invalidation_json == {"rule_index": 1, "values": {"index.return_5d": -3.5}}
        service._features.load_market_rows.assert_not_called()

    def test_horizon_without_rules_is_untouched(self) -> None:
        """没有结构化推翻条件的周期不做判定。"""
        horizon = MagicMock()
        horizon.status = "pending"
        horizon.content_json = {"invalidation_rules": []}
        service = MarketForecastService(MagicMock())
        service._repo = MagicMock()
        service._repo.list_open_horizons.return_value = [horizon]
        service._features = MagicMock()
        service._apply_invalidations(date(2026, 11, 30))
        assert horizon.status == "pending"
        service._features.evaluate_rule_days.assert_not_called()
