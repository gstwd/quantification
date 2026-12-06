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
    ScoredStyle,
    realized_style_outcome,
    score_scenario_paths,
    score_style_view,
    style_axes_alignment,
    style_base_rates,
    style_ratio_change_pct,
    summarize_scorecard,
    summarize_style_scorecard,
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
    ScenarioPathForecastContent,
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

    @staticmethod
    def _check(horizon: MagicMock, context: MarketForecastContext) -> None:
        MarketForecastService._check_base_rate(
            context,
            label=horizon.label,
            index_code=horizon.primary_index_code,
            horizon_key=horizon.key,
            direction=horizon.direction,
            probability_pct=horizon.base_probability_pct,
            reference_pct=horizon.reference_base_rate_pct,
            deviation_note=horizon.base_rate_deviation_note,
        )

    def test_reference_must_match_context(self) -> None:
        """引用的基率必须原样等于 context 中的同方向无条件频率。"""
        with pytest.raises(ValueError, match="reference_base_rate_pct"):
            self._check(
                self._horizon(reference_base_rate_pct=60.0), _base_rates_context(52.0)
            )

    def test_large_deviation_requires_note(self) -> None:
        """偏离超过阈值必须写理由，写了即放行。"""
        context = _base_rates_context(52.0)
        with pytest.raises(ValueError, match="base_rate_deviation_note"):
            self._check(
                self._horizon(base_probability_pct=70.0), context
            )
        self._check(
            self._horizon(base_probability_pct=70.0, base_rate_deviation_note="放量突破"),
            context,
        )

    def test_index_without_rates_must_leave_reference_empty(self) -> None:
        """主指数没有基率时不能编造引用值。"""
        self._check(
            self._horizon(primary_index_code="399006", reference_base_rate_pct=None),
            _base_rates_context(52.0),
        )
        with pytest.raises(ValueError, match="应为空"):
            self._check(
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


def _path_dates() -> list[date]:
    """2026-12-04 之后的 20 个工作日（测试不依赖交易日历）。"""
    from datetime import timedelta

    days: list[date] = []
    current = date(2026, 12, 4)
    while len(days) < 20:
        current += timedelta(days=1)
        if current.weekday() < 5:
            days.append(current)
    return days


def _path(start: float, end: float) -> list[dict]:
    dates = _path_dates()
    step = (end - start) / (len(dates) - 1)
    return [
        {"trade_date": day.isoformat(), "close": round(start + step * index, 2)}
        for index, day in enumerate(dates)
    ]


def _pattern_payload(**updates: object) -> dict:
    payload: dict = {
        "key": "hs_bottom",
        "name": "头肩底",
        "category": "reversal",
        "timeframe": "intermediate",
        "prior_trend": "down",
        "bias": "bullish",
        "status": "forming",
        "start_date": "2026-10-09",
        "structure": "左肩 3575 / 头 3455 / 颈线 3700",
        "trigger_level": 3700,
        "target_price": 3945,
        "volume_check": "右肩缩量，突破需放量",
        "failure_implication": "跌破头部低点转为下降中继",
    }
    payload.update(updates)
    return payload


def _bars(count: int) -> list[dict]:
    """以 2026-12-04 结尾的 count 根工作日 K 线（测试不依赖交易日历）。"""
    from datetime import timedelta

    days: list[date] = []
    current = date(2026, 12, 4)
    while len(days) < count:
        if current.weekday() < 5:
            days.append(current)
        current -= timedelta(days=1)
    return [{"trade_date": day.isoformat(), "close": 3618.69} for day in reversed(days)]


def _path_content_payload(**updates: object) -> dict:
    payload: dict = {
        "schema_version": "market_forecast_v2",
        "forecast_id": "mf_path0001",
        "as_of_trade_date": "2026-12-04",
        "generated_at": "2026-12-05T08:00:00Z",
        "data_cutoff": "2026-12-04 收盘",
        "readiness_status": "ready",
        "daily_report_id": "report-1",
        "fact_snapshot_hash": "fact-1",
        "feature_snapshot_hash": "feature-1",
        "experience_library_hash": "library-1",
        "verdict_title": "反弹试压 3700，区间震荡为基准",
        "verdict": "测试",
        "primary_index_code": "000001",
        "last_close": 3618.69,
        "path_dates": [day.isoformat() for day in _path_dates()],
        "pattern_state": {
            "name": "潜在头肩底",
            "status": "forming",
            "structure": "左肩 3575 / 头 3455 / 颈线 3700",
            "description": "测试",
            "primary_pattern_key": "hs_bottom",
        },
        "patterns": [_pattern_payload()],
        "key_levels": [{"price": 3700, "label": "颈线", "kind": "neckline"}],
        "scenarios": [
            {
                "key": "breakout",
                "label": "头肩底突破",
                "probability_pct": 30,
                "direction": "bullish",
                "summary": "测试",
                "expected_path": "12/10≈3570→1/5≈3800",
                "path_points": _path(3600, 3800),
                "confirmation": "放量站上 3700",
                "invalidation": "跌破 3530",
            },
            {
                "key": "range",
                "label": "区间震荡",
                "probability_pct": 40,
                "direction": "neutral",
                "summary": "测试",
                "expected_path": "3580–3680 往复",
                "path_points": _path(3610, 3640),
                "confirmation": "缩量震荡",
                "invalidation": "突破任一边界",
            },
            {
                "key": "breakdown",
                "label": "破位下行",
                "probability_pct": 30,
                "direction": "bearish",
                "summary": "测试",
                "expected_path": "跌破 3455→1/5≈3360",
                "path_points": _path(3600, 3360),
                "confirmation": "放量跌破 3530",
                "invalidation": "收复 3700",
            },
        ],
        "base_scenario_key": "range",
        "direction": "neutral",
        "direction_probability_pct": 40,
        "reference_base_rate_pct": None,
        "base_rate_deviation_note": None,
        "technical_analysis": "测试",
        "indicators": [
            {
                "key": "ma20",
                "label": "MA20",
                "display_value": "3605",
                "stance": "mixed",
                "note": "走平",
                "source": "context.recent_bars",
            }
        ],
        "invalidations": ["放量突破 3700 或跌破 3530"],
        "invalidation_rules": [],
        "resolution_rules": [{"metric": "end_return_pct", "operator": "gte", "threshold": -2}],
        "probability_changes": [],
        "experience_snapshots": [],
        "revision_action": "initiated",
        "revision_title": "开启情景路径判断链",
        "revision_reason": "测试",
        "chain_id": "mfc_path",
        "previous_horizon_id": None,
        "warnings": [],
        "style_views": [_style_view("size"), _style_view("risk")],
    }
    payload.update(updates)
    return payload


_STYLE_CODES = {"size": ("000016", "000852", 0.45), "risk": ("H30269", "399673", 3.6)}


def _style_view(pair_key: str, **updates: object) -> dict:
    numerator, denominator, ratio = _STYLE_CODES[pair_key]
    payload: dict = {
        "pair_key": pair_key,
        "numerator_code": numerator,
        "denominator_code": denominator,
        "last_ratio": ratio,
        "probabilities": {"numerator": 45, "neutral": 30, "denominator": 25},
        "call": "numerator",
        "call_probability_pct": 45,
        "reference_base_rate_pct": 36.0,
        "base_rate_deviation_note": None,
        "technical_analysis": "比值站上 MA20",
        "confirmation": "比值守住 MA20",
        "invalidation": "比值跌破 MA60",
        "key_levels": [],
        "change_reason": None,
        "ratio_patterns": [],
        "legs": [
            _style_leg(numerator, "numerator"),
            _style_leg(denominator, "denominator"),
        ],
    }
    payload.update(updates)
    return payload


def _style_leg(index_code: str, role: str, **updates: object) -> dict:
    payload: dict = {
        "index_code": index_code,
        "role": role,
        "trend": "up",
        "patterns": [],
        "summary": "站上 MA60",
    }
    payload.update(updates)
    return payload


def _style_fact(pair_key: str, **updates: object) -> dict:
    fact: dict = {
        "pair_key": pair_key,
        "label": {"size": "规模轴", "risk": "风险轴"}[pair_key],
        "last_ratio": _STYLE_CODES[pair_key][2],
        "base_rates": {
            "samples": 2600,
            "effective_samples": 130.0,
            "rates_pct": {"numerator": 36.0, "neutral": 33.0, "denominator": 31.0},
        },
        "prior_view": None,
        "recent_ratio_bars": _bars(60),
        "legs": [
            {"index_code": code, "role": role, "recent_bars": _bars(60)}
            for code, role in zip(_STYLE_CODES[pair_key][:2], ("numerator", "denominator"))
        ],
    }
    fact.update(updates)
    return fact


def _path_context(**updates: object) -> MarketForecastContext:
    fields: dict = {
        "as_of_trade_date": date(2026, 12, 4),
        "next_trade_date": date(2026, 12, 7),
        "target_end_dates": {
            "next_day": date(2026, 12, 7),
            "next_week": date(2026, 12, 11),
            "next_month": date(2027, 1, 1),
            "next_year": date(2027, 12, 3),
        },
        "daily_report_id": "report-1",
        "daily_report_revision_no": 1,
        "fact_snapshot_hash": "fact-1",
        "readiness_status": "ready",
        "data_cutoff": "2026-12-04 收盘",
        "feature_snapshot_hash": "feature-1",
        "experience_library_hash": "library-1",
        "features": {},
        "experience_cards": [],
        "experience_evaluations": [],
        "prior_horizons": [],
        "warnings": [],
        "path_dates": _path_dates(),
        "recent_bars": [{"trade_date": "2026-12-04", "close": 3618.69}],
        "prior_path_forecast": None,
        "style_pairs": [_style_fact("size"), _style_fact("risk")],
    }
    fields.update(updates)
    return MarketForecastContext(**fields)


def _prior(probabilities: dict[str, float]) -> dict:
    return {
        "horizon_id": "mfh_prior",
        "chain_id": "mfc_path",
        "scenarios": [
            {"key": key, "probability_pct": value} for key, value in probabilities.items()
        ],
    }


class TestScenarioPathSchema:
    """情景路径预测（market_forecast_v2）的内容契约。"""

    def test_valid_payload(self) -> None:
        content = ScenarioPathForecastContent.model_validate(_path_content_payload())
        assert content.target_end_date == _path_dates()[-1]

    def test_probabilities_must_sum_to_100(self) -> None:
        payload = _path_content_payload()
        payload["scenarios"][0]["probability_pct"] = 35
        with pytest.raises(ValidationError, match="合计100%"):
            ScenarioPathForecastContent.model_validate(payload)

    def test_path_points_must_align_with_dates(self) -> None:
        payload = _path_content_payload()
        payload["scenarios"][1]["path_points"] = payload["scenarios"][1]["path_points"][:-1]
        with pytest.raises(ValidationError, match="一一对应"):
            ScenarioPathForecastContent.model_validate(payload)

    def test_direction_must_be_top_aggregate(self) -> None:
        with pytest.raises(ValidationError, match="汇总最高"):
            ScenarioPathForecastContent.model_validate(
                _path_content_payload(direction="bullish", direction_probability_pct=30)
            )

    def test_first_point_must_stay_near_last_close(self) -> None:
        payload = _path_content_payload()
        payload["scenarios"][2]["path_points"][0]["close"] = 3300
        with pytest.raises(ValidationError, match="首日点位"):
            ScenarioPathForecastContent.model_validate(payload)

    def test_experience_snapshot_cannot_carry_adjustment(self) -> None:
        snapshot = {
            "experience_id": "exp_1",
            "title": "测试",
            "version": 1,
            "maturity": "validated",
            "applicable": True,
            "triggered": True,
            "trigger_values": {},
            "note": "测试",
            "adjustment_pct": 5,
        }
        with pytest.raises(ValidationError):
            ScenarioPathForecastContent.model_validate(
                _path_content_payload(experience_snapshots=[snapshot])
            )

    def test_legacy_v2_without_patterns_still_parses(self) -> None:
        payload = _path_content_payload()
        payload.pop("patterns")
        payload["pattern_state"].pop("primary_pattern_key")
        content = ScenarioPathForecastContent.model_validate(payload)
        assert content.patterns == []
        assert content.scenarios[0].pattern_keys == []

    @pytest.mark.parametrize(
        ("updates", "message"),
        [
            ({"prior_trend": "sideways"}, "前置趋势"),
            ({"prior_trend": "up", "target_price": None}, "相反"),
            ({"category": "continuation"}, "一致"),
            ({"target_price": 3600}, "高于确认价位"),
            (
                {
                    "category": "bilateral",
                    "status": "confirmed",
                    "bias": "neutral",
                    "target_price": None,
                },
                "突破方向",
            ),
            ({"category": "bilateral", "bias": "neutral"}, "不能给测算目标"),
        ],
    )
    def test_pattern_logic_rules(self, updates: dict, message: str) -> None:
        with pytest.raises(ValidationError, match=message):
            ScenarioPathForecastContent.model_validate(
                _path_content_payload(patterns=[_pattern_payload(**updates)])
            )

    def test_continuation_pattern_follows_prior_trend(self) -> None:
        flag = _pattern_payload(
            key="bull_flag",
            name="上升旗形",
            category="continuation",
            timeframe="short",
            prior_trend="up",
            start_date="2026-11-24",
            trigger_level=3650,
            target_price=3780,
        )
        payload = _path_content_payload(patterns=[_pattern_payload(), flag])
        payload["scenarios"][0]["pattern_keys"] = ["hs_bottom", "bull_flag"]
        content = ScenarioPathForecastContent.model_validate(payload)
        assert [item.key for item in content.patterns] == ["hs_bottom", "bull_flag"]

    def test_pattern_references_must_exist(self) -> None:
        payload = _path_content_payload()
        payload["pattern_state"]["primary_pattern_key"] = "missing"
        with pytest.raises(ValidationError, match="主导形态"):
            ScenarioPathForecastContent.model_validate(payload)
        payload = _path_content_payload()
        payload["scenarios"][0]["pattern_keys"] = ["missing"]
        with pytest.raises(ValidationError, match="不存在的形态"):
            ScenarioPathForecastContent.model_validate(payload)
        with pytest.raises(ValidationError, match="晚于基准日"):
            ScenarioPathForecastContent.model_validate(
                _path_content_payload(patterns=[_pattern_payload(start_date="2026-12-07")])
            )

    def test_detail_union_reads_both_versions(self) -> None:
        from pydantic import TypeAdapter

        from quant_etf_api.schemas.market_research import ForecastContent

        adapter: TypeAdapter = TypeAdapter(ForecastContent)
        assert isinstance(adapter.validate_python(_path_content_payload()), ScenarioPathForecastContent)
        assert isinstance(adapter.validate_python(_forecast_content_payload()), MarketForecastContent)


class TestScenarioPathScoring:
    """情景路径误差。"""

    def test_closest_scenario_and_weighted_mape(self) -> None:
        result = score_scenario_paths(
            [100.0, 102.0],
            [("up", 40.0, [100.0, 102.0]), ("down", 60.0, [99.0, 97.0])],
        )
        assert result is not None
        assert result["closest_scenario"] == "up"
        assert result["closest_probability_pct"] == 40.0
        mape = result["scenario_mape"]
        assert mape["up"] == 0.0
        assert result["probability_weighted_mape"] == pytest.approx(mape["down"] * 0.6, abs=1e-3)

    def test_service_scores_only_v2_content(self) -> None:
        payload = _path_content_payload()
        closes: list[float | None] = [3618.69] + [3620.0] * 20
        scores = MarketForecastService._path_scores(payload, closes, [])
        assert scores is not None and scores["closest_scenario"] == "range"
        assert MarketForecastService._path_scores(_forecast_content_payload(), closes, []) is None
        assert MarketForecastService._path_scores(payload, closes, [date(2026, 12, 7)]) is None


class TestScenarioPathService:
    """情景路径预测的上下文校验与发布。"""

    def _service(self, context: MarketForecastContext) -> MarketForecastService:
        service = MarketForecastService(MagicMock())
        service.context = MagicMock(return_value=context)  # type: ignore[method-assign]
        return service

    def test_first_forecast_initiates_chain(self) -> None:
        content = ScenarioPathForecastContent.model_validate(_path_content_payload())
        self._service(_path_context()).validate_content(content)

    def test_recognized_pattern_must_be_structured(self) -> None:
        payload = _path_content_payload(patterns=[])
        payload["pattern_state"]["primary_pattern_key"] = None
        with pytest.raises(ValueError, match="结构化写出形态"):
            self._service(_path_context()).validate_content(
                ScenarioPathForecastContent.model_validate(payload)
            )
        payload = _path_content_payload()
        payload["pattern_state"]["primary_pattern_key"] = None
        with pytest.raises(ValueError, match="primary_pattern_key"):
            self._service(_path_context()).validate_content(
                ScenarioPathForecastContent.model_validate(payload)
            )
        payload = _path_content_payload(patterns=[])
        payload["pattern_state"].update(status="none", primary_pattern_key=None)
        self._service(_path_context()).validate_content(
            ScenarioPathForecastContent.model_validate(payload)
        )

    def test_pattern_timeframe_must_match_bar_count(self) -> None:
        context = _path_context(recent_bars=_bars(60))
        # 2026-11-24 至 2026-12-04 共 9 根：短期
        short = _path_content_payload(patterns=[_pattern_payload(start_date="2026-11-24")])
        with pytest.raises(ValueError, match="级别应为短期"):
            self._service(context).validate_content(
                ScenarioPathForecastContent.model_validate(short)
            )
        ok = _path_content_payload(
            patterns=[_pattern_payload(start_date="2026-11-24", timeframe="short")]
        )
        self._service(context).validate_content(ScenarioPathForecastContent.model_validate(ok))
        # 起点早于 60 根窗口：至少 61 根，不能标为短期
        early = _path_content_payload(
            patterns=[_pattern_payload(start_date="2026-06-01", timeframe="short")]
        )
        with pytest.raises(ValueError, match="不能低于中期"):
            self._service(context).validate_content(
                ScenarioPathForecastContent.model_validate(early)
            )
        major = _path_content_payload(
            patterns=[_pattern_payload(start_date="2026-06-01", timeframe="major")]
        )
        self._service(context).validate_content(ScenarioPathForecastContent.model_validate(major))

    def test_full_window_pushes_early_patterns_to_major(self) -> None:
        context = _path_context(recent_bars=_bars(120))
        early = _path_content_payload(
            patterns=[_pattern_payload(start_date="2026-01-05", timeframe="intermediate")]
        )
        with pytest.raises(ValueError, match="不能低于大级别"):
            self._service(context).validate_content(
                ScenarioPathForecastContent.model_validate(early)
            )
        # 2026-06-22 至 2026-12-04 共 120 根：仍是中期
        edge = _path_content_payload(
            patterns=[_pattern_payload(start_date="2026-06-22", timeframe="intermediate")]
        )
        self._service(context).validate_content(ScenarioPathForecastContent.model_validate(edge))

    def test_primary_bars_feed_daily_and_weekly_windows(self) -> None:
        rows = []
        for item in _bars(520):
            row = MagicMock()
            row.trade_date = date.fromisoformat(item["trade_date"])
            row.open_price = row.high_price = row.low_price = row.close_price = 3600.0
            row.turnover = 8e11
            rows.append(row)
        service = MarketForecastService(MagicMock())
        service._bars = MagicMock()
        service._bars.find_by_code_date_range.return_value = rows
        bars = service._primary_bars("000001", date(2026, 12, 4))
        daily = service._recent_bars(bars)
        assert len(daily) == 120
        assert daily[0]["ma60"] == 3600.0
        assert daily[-1]["trade_date"] == "2026-12-04"
        assert daily[-1]["turnover_billion"] == 8000.0

        from quant_etf_api.domain.technical.weekly import aggregate_weekly

        weekly = aggregate_weekly(bars, 60)
        assert len(weekly) == 60
        assert weekly[0]["ma40"] == 3600.0
        assert weekly[-1]["week_end"] == "2026-12-04"

    def test_technical_structure_collects_parts_and_errors(self) -> None:
        from quant_etf_api.schemas.market_data import IndexGapOverlay, OverlayGap
        from quant_etf_api.services.technical_overlay_service import TechnicalOverlayNotFound

        service = MarketForecastService(MagicMock())
        service._overlay = MagicMock()
        overlay = MagicMock()
        overlay.model_dump.return_value = {"events": [{"kind": "double_bottom_confirmed"}]}
        service._overlay.overlay.return_value = overlay
        service._overlay.gaps.return_value = IndexGapOverlay(
            index_code="000001",
            start_date=date(2026, 6, 11),
            end_date=date(2026, 12, 4),
            min_gap_pct=0.0,
            gaps=[
                OverlayGap(
                    trade_date=date(2026, 11, 27),
                    direction=1,
                    lower=3560.0,
                    upper=3572.0,
                    size_pct=0.34,
                    fill_date=None,
                )
            ],
        )
        service._overlay.td_status.side_effect = TechnicalOverlayNotFound("没有日线")
        result = service._technical_structure("000001", date(2026, 12, 4), date(2026, 6, 11))
        assert result["overlay"] == {"events": [{"kind": "double_bottom_confirmed"}]}
        overlay.model_dump.assert_called_once_with(mode="json", exclude={"notes"})
        assert result["gaps"][0]["trade_date"] == "2026-11-27"
        assert result["gaps"][0]["fill_date"] is None
        service._overlay.gaps.assert_called_once_with(
            "000001", date(2026, 6, 11), date(2026, 12, 4), 0.0
        )
        assert result["td_sequential"] is None
        assert result["errors"] == ["TD 序列：没有日线"]

    def test_last_close_must_match_context(self) -> None:
        content = ScenarioPathForecastContent.model_validate(
            _path_content_payload(last_close=3600.0)
        )
        with pytest.raises(ValueError, match="last_close"):
            self._service(_path_context()).validate_content(content)

    def test_continuation_requires_prior_binding_and_changes(self) -> None:
        context = _path_context(
            prior_path_forecast=_prior({"breakout": 30, "range": 40, "breakdown": 30})
        )
        unbound = ScenarioPathForecastContent.model_validate(
            _path_content_payload(revision_action="continued")
        )
        with pytest.raises(ValueError, match="未正确绑定"):
            self._service(context).validate_content(unbound)
        bound = _path_content_payload(
            revision_action="continued", previous_horizon_id="mfh_prior"
        )
        self._service(context).validate_content(ScenarioPathForecastContent.model_validate(bound))

    def test_probability_change_must_be_recorded(self) -> None:
        context = _path_context(
            prior_path_forecast=_prior({"breakout": 25, "range": 45, "breakdown": 30})
        )
        base = {"revision_action": "adjusted", "previous_horizon_id": "mfh_prior"}
        missing = ScenarioPathForecastContent.model_validate(_path_content_payload(**base))
        with pytest.raises(ValueError, match="probability_changes"):
            self._service(context).validate_content(missing)
        wrong_from = _path_content_payload(
            **base,
            probability_changes=[
                {"scenario_key": "breakout", "from_pct": 20, "to_pct": 30, "reason": "放量"},
                {"scenario_key": "range", "from_pct": 45, "to_pct": 40, "reason": "试压"},
            ],
        )
        with pytest.raises(ValueError, match="from_pct"):
            self._service(context).validate_content(
                ScenarioPathForecastContent.model_validate(wrong_from)
            )
        recorded = _path_content_payload(
            **base,
            probability_changes=[
                {"scenario_key": "breakout", "from_pct": 25, "to_pct": 30, "reason": "放量"},
                {"scenario_key": "range", "from_pct": 45, "to_pct": 40, "reason": "试压"},
            ],
        )
        self._service(context).validate_content(
            ScenarioPathForecastContent.model_validate(recorded)
        )

    def test_publish_writes_single_horizon_without_experience_weight(self) -> None:
        snapshot = {
            "experience_id": "exp_1",
            "title": "测试",
            "version": 1,
            "maturity": "validated",
            "applicable": True,
            "triggered": True,
            "trigger_values": {"x": 1.0},
            "note": "只记录",
        }
        content = ScenarioPathForecastContent.model_validate(
            _path_content_payload(experience_snapshots=[snapshot])
        )
        repo = MagicMock()
        repo.latest_published.return_value = None
        repo.next_revision.return_value = 2
        service = MarketForecastService(MagicMock())
        service.validate_content = MagicMock()  # type: ignore[method-assign]
        service.get_forecast = MagicMock(return_value=object())  # type: ignore[method-assign]
        service._repo = repo
        service._experience_repo = MagicMock()
        service.publish(content)

        run = repo.add_run.call_args.args[0]
        assert run.generator_version == "personal-market-forecast/v2"
        assert run.payload_version == "market_forecast_v2"
        assert repo.add_horizon.call_count == 1
        horizon = repo.add_horizon.call_args.args[0]
        assert horizon.horizon_key == "next_month"
        assert horizon.experience_adjustment_pct == 0.0
        assert horizon.base_probability_pct == horizon.direction_probability_pct == 40
        case = service._experience_repo.add_case.call_args.args[0]
        assert case.used_in_prediction is False
        assert case.adjustment_pct == 0.0
        assert repo.add_revision.call_args.args[0].is_branch_start is True

    def test_path_history_route_registered(self) -> None:
        paths = app.openapi()["paths"]
        assert set(paths["/api/market-forecasts/{as_of_trade_date}/path-history"]) == {"get"}


class TestStyleViewSchema:
    """风格对判断（style_views）的内容契约。"""

    def test_legacy_v2_without_style_views_still_parses(self) -> None:
        payload = _path_content_payload()
        payload.pop("style_views")
        assert ScenarioPathForecastContent.model_validate(payload).style_views == []

    @pytest.mark.parametrize(
        ("updates", "message"),
        [
            ({"probabilities": {"numerator": 50, "neutral": 30, "denominator": 25}}, "合计100%"),
            ({"call": "neutral", "call_probability_pct": 30}, "概率最高"),
            ({"call_probability_pct": 40}, "等于该类概率"),
            ({"numerator_code": "000300"}, "000016/000852"),
        ],
    )
    def test_view_rules(self, updates: dict, message: str) -> None:
        payload = _path_content_payload(
            style_views=[_style_view("size", **updates), _style_view("risk")]
        )
        with pytest.raises(ValidationError, match=message):
            ScenarioPathForecastContent.model_validate(payload)

    def test_pair_cannot_repeat(self) -> None:
        payload = _path_content_payload(style_views=[_style_view("size"), _style_view("size")])
        with pytest.raises(ValidationError, match="只能判断一次"):
            ScenarioPathForecastContent.model_validate(payload)

    def test_view_without_legs_still_parses(self) -> None:
        view = _style_view("size")
        view.pop("legs")
        view.pop("ratio_patterns")
        payload = _path_content_payload(style_views=[view, _style_view("risk")])
        parsed = ScenarioPathForecastContent.model_validate(payload)
        assert parsed.style_views[0].legs == []
        assert parsed.style_views[0].ratio_patterns == []

    @pytest.mark.parametrize(
        ("legs", "message"),
        [
            ([_style_leg("000300", "numerator"), _style_leg("000852", "denominator")], "必须是"),
            ([_style_leg("000852", "numerator"), _style_leg("000016", "denominator")], "必须是"),
            ([_style_leg("000016", "numerator"), _style_leg("000016", "numerator")], "不能重复"),
            (
                [
                    _style_leg(
                        "000016", "numerator", patterns=[_pattern_payload(), _pattern_payload()]
                    ),
                    _style_leg("000852", "denominator"),
                ],
                "形态键不能重复",
            ),
        ],
    )
    def test_leg_rules(self, legs: list[dict], message: str) -> None:
        payload = _path_content_payload(
            style_views=[_style_view("size", legs=legs), _style_view("risk")]
        )
        with pytest.raises(ValidationError, match=message):
            ScenarioPathForecastContent.model_validate(payload)

    def test_leg_pattern_uses_chart_pattern_logic(self) -> None:
        leg = _style_leg("000016", "numerator", patterns=[_pattern_payload(bias="bearish")])
        payload = _path_content_payload(
            style_views=[
                _style_view("size", legs=[leg, _style_leg("000852", "denominator")]),
                _style_view("risk"),
            ]
        )
        with pytest.raises(ValidationError, match="反转形态的方向"):
            ScenarioPathForecastContent.model_validate(payload)


class TestStyleScoring:
    """风格对比值、三分类判定、基率与成绩单。"""

    def test_ratio_change_and_missing_data(self) -> None:
        assert style_ratio_change_pct([100.0, 110.0], [200.0, 200.0]) == pytest.approx(10.0)
        assert style_ratio_change_pct([100.0, 100.0], [100.0, 125.0]) == pytest.approx(-20.0)
        assert style_ratio_change_pct([100.0, None], [100.0, 100.0]) is None
        assert style_ratio_change_pct([100.0], [100.0]) is None

    @pytest.mark.parametrize(
        ("pair_key", "change", "expected"),
        [
            ("size", 2.6, "numerator"),
            ("size", 2.5, "neutral"),
            ("size", -2.6, "denominator"),
            ("risk", 3.0, "neutral"),
            ("risk", -3.6, "denominator"),
        ],
    )
    def test_neutral_band_per_pair(self, pair_key: str, change: float, expected: str) -> None:
        assert realized_style_outcome(change, pair_key) == expected

    def test_base_rates_use_completed_windows(self) -> None:
        numerator = [100.0] * 21 + [110.0]
        denominator = [100.0] * 22
        rates = style_base_rates(numerator, denominator, pair_key="size", horizon_days=20)
        assert rates is not None
        assert rates["samples"] == 2
        assert rates["rates_pct"] == {"numerator": 50.0, "neutral": 50.0, "denominator": 0.0}
        assert style_base_rates([100.0] * 5, [100.0] * 5, pair_key="size") is None

    def test_score_hit_brier_and_unscorable(self) -> None:
        scored = score_style_view(
            pair_key="size",
            probabilities={"numerator": 60, "neutral": 30, "denominator": 10},
            call="numerator",
            call_probability_pct=60,
            reference_probability_pct=36.0,
            change_pct=4.0,
        )
        assert scored["realized"] == "numerator"
        assert scored["call_hit"] is True
        assert scored["brier_score"] == pytest.approx(0.16)
        assert scored["multiclass_brier_score"] == pytest.approx(0.16 + 0.09 + 0.01)
        assert scored["climatology_brier_score"] == pytest.approx(0.4096)
        assert scored["resolution_caliber"] == "style_pair_v1"
        missing = score_style_view(
            pair_key="size",
            probabilities={"numerator": 60, "neutral": 30, "denominator": 10},
            call="numerator",
            call_probability_pct=60,
            reference_probability_pct=None,
            change_pct=None,
        )
        assert missing["call_hit"] is None and missing["realized"] is None

    def test_alignment(self) -> None:
        assert style_axes_alignment({"size": "numerator", "risk": "numerator"}) == "aligned"
        assert style_axes_alignment({"size": "numerator", "risk": "denominator"}) == "diverged"
        assert style_axes_alignment({"size": "neutral", "risk": "numerator"}) is None
        assert style_axes_alignment({"size": "numerator"}) is None

    def test_scorecard_groups_alignment(self) -> None:
        def row(pair: str, hit: bool | None, alignment: str | None) -> ScoredStyle:
            return ScoredStyle(
                pair_key=pair,
                call_hit=hit,
                call_probability_pct=50.0,
                brier_score=None if hit is None else (0.25 if hit else 0.25),
                multiclass_brier_score=None,
                climatology_brier_score=None,
                alignment=alignment,
            )

        result = summarize_style_scorecard(
            [
                row("risk", True, "aligned"),
                row("size", True, "aligned"),
                row("size", False, "diverged"),
                row("size", True, None),
                row("size", None, "aligned"),
            ]
        )
        assert [item["pair_key"] for item in result] == ["size", "risk"]
        size = result[0]
        assert size["resolved"] == 4 and size["scored"] == 3
        assert size["hit_rate_pct"] == pytest.approx(66.67)
        assert size["aligned_scored"] == 1 and size["aligned_hit_rate_pct"] == 100.0
        assert size["diverged_scored"] == 1 and size["diverged_hit_rate_pct"] == 0.0


class TestStyleViewService:
    """风格对的 context 事实、发布校验、结算与成绩单。"""

    def _service(self, context: MarketForecastContext) -> MarketForecastService:
        service = MarketForecastService(MagicMock())
        service.context = MagicMock(return_value=context)  # type: ignore[method-assign]
        return service

    def _validate(self, payload: dict, context: MarketForecastContext | None = None) -> None:
        self._service(context or _path_context()).validate_content(
            ScenarioPathForecastContent.model_validate(payload)
        )

    def test_both_axes_required(self) -> None:
        with pytest.raises(ValueError, match="缺少：risk"):
            self._validate(_path_content_payload(style_views=[_style_view("size")]))

    def test_last_ratio_and_reference_must_match_context(self) -> None:
        with pytest.raises(ValueError, match="last_ratio"):
            self._validate(
                _path_content_payload(
                    style_views=[_style_view("size", last_ratio=0.46), _style_view("risk")]
                )
            )
        with pytest.raises(ValueError, match="同类别频率 36.0"):
            self._validate(
                _path_content_payload(
                    style_views=[
                        _style_view("size", reference_base_rate_pct=33.0),
                        _style_view("risk"),
                    ]
                )
            )
        no_rates = _path_context(
            style_pairs=[_style_fact("size", base_rates=None), _style_fact("risk")]
        )
        with pytest.raises(ValueError, match="应为空"):
            self._validate(_path_content_payload(), no_rates)

    def test_large_deviation_requires_note(self) -> None:
        bold = {
            "probabilities": {"numerator": 70, "neutral": 20, "denominator": 10},
            "call_probability_pct": 70,
        }
        with pytest.raises(ValueError, match="base_rate_deviation_note"):
            self._validate(
                _path_content_payload(style_views=[_style_view("size", **bold), _style_view("risk")])
            )
        noted = _style_view("size", **bold, base_rate_deviation_note="比值放量突破年内高点")
        self._validate(_path_content_payload(style_views=[noted, _style_view("risk")]))

    def test_change_reason_required_when_probabilities_move(self) -> None:
        prior = {
            "probabilities": {"numerator": 40, "neutral": 30, "denominator": 30},
            "call": "numerator",
        }
        context = _path_context(
            style_pairs=[_style_fact("size", prior_view=prior), _style_fact("risk")]
        )
        with pytest.raises(ValueError, match="change_reason"):
            self._validate(_path_content_payload(), context)
        reasoned = _style_view("size", change_reason="比值站稳 MA20")
        self._validate(_path_content_payload(style_views=[reasoned, _style_view("risk")]), context)

    def test_pair_facts_from_aligned_closes(self) -> None:
        from datetime import timedelta

        from quant_etf_api.domain.research.market_forecast import STYLE_PAIRS

        dates = [date(2026, 1, 1) + timedelta(days=index) for index in range(300)]
        nums = [100.0 + index * 0.1 for index in range(300)]
        dens = [100.0] * 300
        prior = {"probabilities": {"numerator": 50}, "call": "numerator", "extra": "x"}
        facts = MarketForecastService._style_pair_facts(
            STYLE_PAIRS["size"], dates, nums, dens, prior
        )
        assert facts["last_ratio"] == round(nums[-1] / 100.0, 4)
        assert facts["changes_pct"]["20d"] == pytest.approx(
            round((nums[-1] / nums[-21] - 1) * 100, 2)
        )
        assert facts["distance_to_250d_high_pct"] == 0.0
        assert len(facts["recent_ratio_bars"]) == 120
        assert facts["recent_ratio_bars"][-1]["ma60"] is not None
        assert facts["base_rates"]["samples"] == 280
        assert facts["base_rates"]["sample_end"] == dates[-21].isoformat()
        assert "extra" not in facts["prior_view"]

    def test_both_legs_required(self) -> None:
        with pytest.raises(ValueError, match="必须分析两条腿 000016、000852"):
            self._validate(
                _path_content_payload(
                    style_views=[
                        _style_view("size", legs=[_style_leg("000016", "numerator")]),
                        _style_view("risk"),
                    ]
                )
            )

    def test_leg_and_ratio_pattern_timeframes_follow_their_bars(self) -> None:
        good = _style_leg("000852", "denominator", patterns=[_pattern_payload()])
        self._validate(
            _path_content_payload(
                style_views=[
                    _style_view("size", legs=[_style_leg("000016", "numerator"), good]),
                    _style_view("risk"),
                ]
            )
        )
        bad = _style_leg("000852", "denominator", patterns=[_pattern_payload(timeframe="short")])
        with pytest.raises(ValueError, match="规模轴 000852 形态 hs_bottom .*级别应为中期"):
            self._validate(
                _path_content_payload(
                    style_views=[
                        _style_view("size", legs=[_style_leg("000016", "numerator"), bad]),
                        _style_view("risk"),
                    ]
                )
            )
        ratio_bad = _pattern_payload(timeframe="major", trigger_level=0.46, target_price=0.5)
        with pytest.raises(ValueError, match="风险轴比值形态 hs_bottom"):
            self._validate(
                _path_content_payload(
                    style_views=[
                        _style_view("size"),
                        _style_view("risk", ratio_patterns=[ratio_bad]),
                    ]
                )
            )

    def test_pattern_cannot_start_after_as_of(self) -> None:
        late = _style_leg(
            "000016", "numerator", patterns=[_pattern_payload(start_date="2026-12-07")]
        )
        with pytest.raises(ValueError, match="起点晚于基准日"):
            self._validate(
                _path_content_payload(
                    style_views=[
                        _style_view("size", legs=[late, _style_leg("000852", "denominator")]),
                        _style_view("risk"),
                    ]
                )
            )

    def test_context_adds_leg_and_ratio_structure(self) -> None:
        from datetime import timedelta

        from quant_etf_api.domain.research.market_forecast import STYLE_PAIRS

        service = MarketForecastService(MagicMock())
        days = [date(2025, 9, 1) + timedelta(days=index) for index in range(460)]
        days = [day for day in days if day.weekday() < 5 and day <= date(2026, 12, 4)]
        as_of = days[-1]

        def bars(code: str, start: date, end: date) -> list[MagicMock]:
            rows = []
            for index, day in enumerate(days):
                if not start <= day <= end:
                    continue
                row = MagicMock()
                row.trade_date = day
                price = 100.0 + (index % 17) * (2.0 if code == "000016" else 1.0)
                row.open_price = row.high_price = row.low_price = row.close_price = price
                row.high_price = price + 1
                row.low_price = price - 1
                row.turnover = 1e10
                rows.append(row)
            return rows

        service._bars = MagicMock()
        service._bars.find_by_code_date_range.side_effect = bars
        service._technical_structure = MagicMock(  # type: ignore[method-assign]
            return_value={"overlay": None, "gaps": [], "td_sequential": None, "errors": []}
        )
        facts = service._style_pairs(as_of, None)
        size = facts[0]
        assert [leg["index_code"] for leg in size["legs"]] == [
            STYLE_PAIRS["size"].numerator_code,
            STYLE_PAIRS["size"].denominator_code,
        ]
        assert [leg["role"] for leg in size["legs"]] == ["numerator", "denominator"]
        assert size["legs"][0]["recent_bars"][-1]["trade_date"] == as_of.isoformat()
        assert size["legs"][0]["recent_weekly_bars"]
        overlay = size["ratio_structure"]["overlay"]
        assert size["ratio_structure"]["errors"] == []
        assert overlay["index_code"] == "000016/000852"
        assert overlay["as_of"] == as_of.isoformat()

    def test_context_requires_style_leg_on_as_of(self) -> None:
        service = MarketForecastService(MagicMock())
        service._bars = MagicMock()
        service._bars.find_by_code_date_range.return_value = []
        with pytest.raises(ValueError, match="规模轴缺少 000016"):
            service._style_pairs(date(2026, 12, 4), None)

    def _resolve_service(self, closes_by_code: dict[str, dict[date, float]]) -> MarketForecastService:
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
            "primary_index_code": "000001",
            "resolution_rules": [{"metric": "end_return_pct", "operator": "gt", "threshold": 0}],
            "scenarios": [{"direction": "bullish", "probability_pct": 100}],
            "style_views": [_style_view("size"), _style_view("risk", call="denominator",
                probabilities={"numerator": 25, "neutral": 30, "denominator": 45},
                reference_base_rate_pct=31.0)],
        }
        service._repo.list_due_horizons.return_value = [horizon]
        week = [date(2026, 11, d) for d in (24, 25, 26, 27, 30)]

        def future(start: date, count: int) -> list[date]:
            return week[:count] if start == horizon.target_start_date else [date(2026, 12, 1)]

        service._daily_repo.future_trading_dates.side_effect = future

        def bars(code: str, _start: date, _end: date) -> list[MagicMock]:
            rows = []
            for day, close in closes_by_code.get(code, {}).items():
                row = MagicMock()
                row.trade_date = day
                row.close_price = close
                rows.append(row)
            return rows

        service._bars.find_by_code_date_range.side_effect = bars
        return service

    @staticmethod
    def _flat(value: float, end_value: float | None = None) -> dict[date, float]:
        days = [date(2026, 11, d) for d in (23, 24, 25, 26, 27, 30)]
        closes = {day: value for day in days}
        if end_value is not None:
            closes[days[-1]] = end_value
        return closes

    def test_resolve_waits_for_style_leg_and_scores_both_axes(self) -> None:
        closes = {
            "000001": self._flat(3600.0, 3700.0),
            "000016": self._flat(3000.0, 3150.0),
            "000852": self._flat(6000.0),
            "H30269": self._flat(10000.0),
            "399673": self._flat(2500.0),
        }
        partial = dict(closes)
        partial["399673"] = {
            day: value for day, value in closes["399673"].items() if day != date(2026, 11, 30)
        }
        waiting = self._resolve_service(partial).resolve(date(2026, 12, 1))
        assert waiting.resolved == []
        assert waiting.waiting[0].missing_dates == [date(2026, 11, 30)]

        service = self._resolve_service(closes)
        result = service.resolve(date(2026, 12, 1))
        scores = result.resolved[0].style_scores
        assert scores is not None
        size, risk = scores
        assert size["realized"] == "numerator" and size["call_hit"] is True
        assert size["change_pct"] == pytest.approx(5.0)
        assert risk["realized"] == "neutral" and risk["call_hit"] is False
        assert size["alignment"] == risk["alignment"] == "diverged"
        written = service._repo.add_outcome.call_args.args[0]
        assert written.metrics_json["style_scores"][0]["resolution_caliber"] == "style_pair_v1"

    def test_scorecard_collects_style_rows(self) -> None:
        outcome = MagicMock()
        outcome.result_status = "hit"
        outcome.direction_hit = True
        outcome.brier_score = 0.16
        outcome.metrics_json = {
            "resolution_caliber": "scenario_path_v1",
            "style_scores": [
                {
                    "pair_key": "size",
                    "call_hit": True,
                    "call_probability_pct": 45,
                    "brier_score": 0.3025,
                    "multiclass_brier_score": 0.5,
                    "climatology_brier_score": 0.4096,
                    "alignment": "aligned",
                }
            ],
        }
        horizon = MagicMock()
        horizon.horizon_key = "next_month"
        horizon.direction_probability_pct = 60.0
        service = MarketForecastService(MagicMock())
        service._repo = MagicMock()
        service._repo.list_scored_outcomes.return_value = [(outcome, horizon)]
        card = service.scorecard()
        assert [row.pair_key for row in card.style_rows] == ["size"]
        assert card.style_rows[0].aligned_hit_rate_pct == 100.0
        assert card.style_neutral_band_pct == {"size": 2.5, "risk": 3.5}
