"""个人市场预测（未来一个月情景路径）的纯规则和接口契约测试。"""

from __future__ import annotations

from datetime import date, timedelta
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from quant_etf_api.domain.research.campaign import check_command_allowed
from quant_etf_api.domain.research.conditions import (
    FeatureCondition,
    condition_matches,
    match_conditions,
    wilson_interval,
)
from quant_etf_api.domain.research.market_forecast import (
    BaseRateDimension,
    ResolutionRule,
    ScoredOutcome,
    compute_base_rates,
    evaluate_resolution_rules,
    independent_subsample,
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
)
from quant_etf_api.main import app
from quant_etf_api.schemas.market_research import (
    BaseRateCellView,
    HorizonBaseRates,
    MarketForecastContext,
    ScenarioPathForecastContent,
)
from quant_etf_api.services.market_forecast_service import MarketForecastService


class TestFeatureConditions:
    """结构化特征条件判断与 Wilson 区间。"""

    def test_missing_feature_never_matches(self) -> None:
        """缺失特征不能把条件误判为成立。"""
        condition = FeatureCondition("market.sentiment_score", "lt", 20)
        assert condition_matches(condition, None) is False
        assert condition_matches(condition, 15) is True

    def test_wilson_interval_bounds(self) -> None:
        """Wilson 区间落在 0–100 之间且下限小于上限；样本为 0 时返回 (0, 0)。"""
        low, high = wilson_interval(6, 9)
        assert 0 <= low < high <= 100
        assert wilson_interval(0, 0) == (0.0, 0.0)


class TestForecastRules:
    """预测概率与判断链规则。"""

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
            [100.0, 101.0, 103.0],
            start_index=0,
            horizon_days=2,
        )
        rules = evaluate_resolution_rules(
            [ResolutionRule("end_return_pct", "gt", 0.0)], metrics, {}, None
        )
        outcome = resolve_forecast_outcome(
            direction="bullish",
            direction_probability_pct=70,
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
        assert outcome.brier_score == pytest.approx(0.09)
        assert outcome.climatology_brier_score == pytest.approx(0.2025)
        assert outcome.multiclass_brier_score == pytest.approx(0.09 + 0.04 + 0.01)

    def test_neutral_band(self) -> None:
        """期末收益落在 ±2% 内判为中性，超出则按正负判方向。"""
        assert realized_direction(1.0) == "neutral"
        assert realized_direction(-1.9) == "neutral"
        assert realized_direction(2.5) == "bullish"
        assert realized_direction(-9.0) == "bearish"

    def test_partial_when_rules_disagree_with_direction(self) -> None:
        """方向命中但结算规则未全中记 partial。"""
        metrics = {"end_return_pct": 3.0, "max_drawdown_pct": -4.0}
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
            direction="bullish",
            direction_probability_pct=60,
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
            direction="bullish",
            direction_probability_pct=65,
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
            direction="bearish",
            direction_probability_pct=60,
            metrics={"end_return_pct": None},
            rule_results=[],
            scenarios=[],
            reference_probability_pct=None,
            invalidated=False,
        )
        assert outcome.result_status == "unscorable"
        assert outcome.brier_score is None

    def test_scorecard_groups_by_caliber(self) -> None:
        """成绩单按口径分组统计命中率与校准，不含周期与基础 Brier。"""
        window = (date(2026, 11, 2), date(2026, 11, 30))
        rows = [
            ScoredOutcome("scenario_path_v1", "hit", True, "all", 70, 0.09, None, None, *window),
            ScoredOutcome("scenario_path_v1", "miss", False, "none", 70, 0.49, None, None, *window),
            ScoredOutcome(
                "scenario_path_v1", "unscorable", None, None, 70, None, None, None, *window
            ),
        ]
        result = summarize_scorecard(rows)
        assert [item["caliber"] for item in result] == ["scenario_path_v1"]
        v2 = result[0]
        assert "horizon_key" not in v2
        assert "mean_base_brier" not in v2
        assert v2["resolved"] == 3
        assert v2["scored"] == 2
        assert v2["unscorable"] == 1
        assert v2["direction_hit_rate_pct"] == 50.0
        assert "experience_gain" not in v2
        assert v2["calibration"] == [
            {
                "low_pct": 70.0,
                "high_pct": 80.0,
                "count": 2,
                "mean_probability_pct": 70.0,
                "hit_rate_pct": 50.0,
            }
        ]
        # 两条计分预测窗口相同，只算一个独立样本；不可计分的不参与选取
        assert v2["independent_scored"] == 1
        assert v2["independent_hit_rate_pct"] == 100.0
        assert v2["independent_mean_brier"] == 0.09

    def test_independent_subsample_skips_overlapping_windows(self) -> None:
        """按基准日贪心选取：基准日不早于上一条截止日才入选，恰好相接也算独立。"""

        def row(start: date, end: date, hit: bool) -> ScoredOutcome:
            status = "hit" if hit else "miss"
            return ScoredOutcome(
                "scenario_path_v1", status, hit, None, 60, None, None, None, start, end
            )

        rows = [
            row(date(2026, 12, 7), date(2027, 1, 5), False),
            row(date(2026, 12, 4), date(2027, 1, 4), True),
            row(date(2026, 12, 8), date(2027, 1, 6), False),
            row(date(2027, 1, 4), date(2027, 2, 1), True),
            row(date(2027, 1, 20), date(2027, 2, 18), False),
            row(date(2027, 2, 2), date(2027, 3, 3), True),
        ]
        picked = independent_subsample(rows)
        assert [item.target_start_date for item in picked] == [
            date(2026, 12, 4),
            date(2027, 1, 4),
            date(2027, 2, 2),
        ]
        summary = summarize_scorecard(rows)[0]
        assert summary["scored"] == 6 and summary["direction_hit_rate_pct"] == 50.0
        assert summary["independent_scored"] == 3
        assert summary["independent_hit_rate_pct"] == 100.0


class TestForecastResolveService:
    """结算服务的数据完整性与口径标注。"""

    def _service(self, closes: dict[date, float], as_of_after: list[date]) -> MarketForecastService:
        service = MarketForecastService(MagicMock())
        service._db = MagicMock()
        service._repo = MagicMock()
        service._daily_repo = MagicMock()
        service._bars = MagicMock()
        horizon = MagicMock()
        horizon.horizon_id = "h1"
        horizon.horizon_key = "next_month"
        horizon.target_start_date = date(2026, 11, 23)
        horizon.target_end_date = date(2026, 11, 30)
        horizon.direction = "bullish"
        horizon.direction_probability_pct = 60.0
        horizon.status = "pending"
        horizon.content_json = {
            "primary_index_code": "000300",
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
        assert result.resolved[0].caliber == "scenario_path_v1"

    def test_resolves_with_complete_bars(self) -> None:
        """行情完整时结算并写入口径标记。"""
        closes = {date(2026, 11, d): 100.0 + d for d in (23, 24, 25, 26, 27, 30)}
        service = self._service(closes, as_of_after=[date(2026, 12, 1)])
        result = service.resolve(date(2026, 12, 1))
        view = result.resolved[0]
        assert view.result_status == "hit"
        assert view.rules_hit == "all"
        written = service._repo.add_outcome.call_args.args[0]
        assert written.metrics_json["resolution_caliber"] == "scenario_path_v1"
        assert "range_hit" not in written.__table__.columns


class TestSchemasAndApi:
    """预测 schema 与只读 API 契约。"""

    def test_readonly_routes_registered(self) -> None:
        """新接口只暴露GET。"""
        paths = app.openapi()["paths"]
        assert set(paths["/api/market-forecasts"]) == {"get"}
        assert set(paths["/api/market-forecasts/{as_of_trade_date}"]) == {"get"}
        assert "/api/market-forecasts/{as_of_trade_date}/history" not in paths
        assert set(paths["/api/market-forecasts/scorecard"]) == {"get"}
        assert paths["/api/market-forecasts/scorecard"]["get"].get("parameters", []) == []
        assert not any(path.startswith("/api/experience-cards") for path in paths)

    def test_no_experience_card_cli(self) -> None:
        """CLI 不提供 experience-card 命令组。"""
        import quant_etf_api.cli as cli

        with pytest.raises(SystemExit):
            cli._build_parser().parse_args(["experience-card", "list"])

    def test_campaign_mode_rejects_personal_research_commands(self) -> None:
        """策略研究战役不能生成或查询个人预测。"""
        assert check_command_allowed("personal-forecast", "publish", {}) is not None
        assert check_command_allowed("personal-forecast", "scorecard", {}) is not None

class TestBaseRates:
    """历史基率的无前视与分桶。"""

    def test_only_completed_windows_are_counted(self) -> None:
        """基准日前最后 20 个交易日没有完整结果窗口，不进入样本。"""
        days = [date(2026, 1, 1) + timedelta(days=i) for i in range(30)]
        closes = [100.0] * 29 + [120.0]
        rows = [{"f": float(i)} for i in range(30)]
        result = compute_base_rates(days, closes, rows, current_row=rows[-1], dimensions=[])
        assert result is not None
        assert result.unconditional.samples == 10
        assert result.sample_end == days[9]
        # 最后一天的 +20% 跳升只出现在第 10 个样本的结果中，没有更晚的样本
        assert result.unconditional.rates_pct["bullish"] == pytest.approx(10.0, abs=0.01)

    def test_conditional_bucket_uses_current_state(self) -> None:
        """条件频率只返回当前状态所在的三分位桶。"""
        days = [date(2025, 1, 1) + timedelta(days=i) for i in range(60)]
        closes = [100.0 + (i % 2) for i in range(len(days))]
        rows = [{"f": float(i)} for i in range(len(days))]
        dimension = BaseRateDimension(name="f", label="F", feature_key="f")
        result = compute_base_rates(
            days,
            closes,
            rows,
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
                neutral_band_pct=2.0,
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
            label="情景路径预测",
            primary_index_code="000300",
            direction="bullish",
            direction_probability_pct=55.0,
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
            direction=horizon.direction,
            probability_pct=horizon.direction_probability_pct,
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
                self._horizon(direction_probability_pct=70.0), context
            )
        self._check(
            self._horizon(direction_probability_pct=70.0, base_rate_deviation_note="放量突破"),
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
        conditions = [
            FeatureCondition("a", "gt", 1.0),
            FeatureCondition("b", "lt", 0.0),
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
        "invalidation_rules": [
            {
                "index_code": "000001",
                "conditions": [
                    {
                        "feature": {"source": "index", "key": "close", "params": {}},
                        "operator": "lt",
                        "threshold": 3455,
                    }
                ],
            }
        ],
        "resolution_rules": [{"metric": "end_return_pct", "operator": "gte", "threshold": -2}],
        "probability_changes": [],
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
        "daily_report_id": "report-1",
        "daily_report_revision_no": 1,
        "fact_snapshot_hash": "fact-1",
        "readiness_status": "ready",
        "data_cutoff": "2026-12-04 收盘",
        "feature_snapshot_hash": "feature-1",
        "features": {},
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

    def test_experience_fields_rejected(self) -> None:
        """情景路径契约不含经验卡字段，携带时按未知字段拒绝。"""
        for key, value in (("experience_snapshots", []), ("experience_library_hash", "x")):
            payload = _path_content_payload()
            payload[key] = value
            with pytest.raises(ValidationError):
                ScenarioPathForecastContent.model_validate(payload)

    def test_primary_pattern_key_is_required_field(self) -> None:
        """``primary_pattern_key`` 必须显式给出；识别到形态时不能为空。"""
        payload = _path_content_payload()
        payload["pattern_state"].pop("primary_pattern_key")
        with pytest.raises(ValidationError, match="primary_pattern_key"):
            ScenarioPathForecastContent.model_validate(payload)
        payload = _path_content_payload(patterns=[])
        payload["pattern_state"].update(status="none", primary_pattern_key=None)
        content = ScenarioPathForecastContent.model_validate(payload)
        assert content.patterns == []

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

    def test_v1_payload_rejected(self) -> None:
        """四周期 ``market_forecast_v1`` 内容不再被接受。"""
        with pytest.raises(ValidationError):
            ScenarioPathForecastContent.model_validate(
                _path_content_payload(schema_version="market_forecast_v1")
            )

    def test_invalidation_rule_must_target_primary_index(self) -> None:
        """推翻条件漏写 index_code 时会落到 StructuredRule 缺省的沪深300，必须拒绝。"""
        condition = {
            "feature": {"source": "index", "key": "return_1d", "params": {}},
            "operator": "lt",
            "threshold": -3,
        }
        payload = _path_content_payload(invalidation_rules=[{"conditions": [condition]}])
        with pytest.raises(ValidationError, match="主指数 000001"):
            ScenarioPathForecastContent.model_validate(payload)
        payload = _path_content_payload(
            invalidation_rules=[{"index_code": "000001", "conditions": [condition]}]
        )
        content = ScenarioPathForecastContent.model_validate(payload)
        assert content.invalidation_rules[0].index_code == "000001"

    def test_relative_rule_requires_benchmark(self) -> None:
        """没有基准的相对收益规则结算时永远无法判定，发布前拒绝。"""
        rule = {"metric": "relative_return_pct", "operator": "gt", "threshold": 0}
        for benchmark in (None, " "):
            payload = _path_content_payload(
                resolution_rules=[{**rule, "benchmark_index_code": benchmark}]
            )
            with pytest.raises(ValidationError, match="benchmark_index_code"):
                ScenarioPathForecastContent.model_validate(payload)
        payload = _path_content_payload(
            resolution_rules=[{**rule, "benchmark_index_code": "000300"}]
        )
        content = ScenarioPathForecastContent.model_validate(payload)
        assert content.resolution_rules[0].benchmark_index_code == "000300"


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

    def test_service_path_scores_skip_missing_bars(self) -> None:
        payload = _path_content_payload()
        closes: list[float | None] = [3618.69] + [3620.0] * 20
        scores = MarketForecastService._path_scores(payload, closes, [])
        assert scores is not None and scores["closest_scenario"] == "range"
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

    def test_publish_requires_structured_invalidation(self) -> None:
        """发布时至少一条结构化推翻条件；schema 本身仍接受空列表，存量内容可读。"""
        content = ScenarioPathForecastContent.model_validate(
            _path_content_payload(invalidation_rules=[])
        )
        with pytest.raises(ValueError, match="结构化推翻条件"):
            self._service(_path_context()).validate_content(content)
        unknown = _path_content_payload()
        unknown["invalidation_rules"][0]["conditions"][0]["feature"]["key"] = "no_such"
        with pytest.raises(ValueError, match="推翻条件无法判定"):
            self._service(_path_context()).validate_content(
                ScenarioPathForecastContent.model_validate(unknown)
            )
        self._service(_path_context()).validate_content(
            ScenarioPathForecastContent.model_validate(_path_content_payload())
        )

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

    def test_publish_writes_single_horizon(self) -> None:
        content = ScenarioPathForecastContent.model_validate(_path_content_payload())
        repo = MagicMock()
        repo.latest_published.return_value = None
        repo.next_revision.return_value = 2
        service = MarketForecastService(MagicMock())
        service.validate_content = MagicMock()  # type: ignore[method-assign]
        service.get_forecast = MagicMock(return_value=object())  # type: ignore[method-assign]
        service._repo = repo
        service.publish(content)

        run = repo.add_run.call_args.args[0]
        assert run.generator_version == "personal-market-forecast/v2"
        assert run.payload_version == "market_forecast_v2"
        assert repo.add_horizon.call_count == 1
        horizon = repo.add_horizon.call_args.args[0]
        assert horizon.horizon_key == "next_month"
        assert horizon.direction_probability_pct == 40
        assert "base_probability_pct" not in horizon.__table__.columns
        assert repo.add_revision.call_args.args[0].is_branch_start is True

    def test_path_history_route_registered(self) -> None:
        paths = app.openapi()["paths"]
        assert set(paths["/api/market-forecasts/{as_of_trade_date}/path-history"]) == {"get"}


class TestStyleViewSchema:
    """风格对判断（style_views）的内容契约。"""

    def test_style_views_required_for_both_axes(self) -> None:
        payload = _path_content_payload()
        payload.pop("style_views")
        with pytest.raises(ValidationError, match="style_views"):
            ScenarioPathForecastContent.model_validate(payload)
        with pytest.raises(ValidationError, match="缺少：risk"):
            ScenarioPathForecastContent.model_validate(
                _path_content_payload(style_views=[_style_view("size")])
            )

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

    def test_legs_required(self) -> None:
        """每个风格对必须恰好给出两条腿；比值形态可为空。"""
        view = _style_view("size")
        view.pop("legs")
        with pytest.raises(ValidationError, match="legs"):
            ScenarioPathForecastContent.model_validate(
                _path_content_payload(style_views=[view, _style_view("risk")])
            )
        with pytest.raises(ValidationError, match="at least 2"):
            ScenarioPathForecastContent.model_validate(
                _path_content_payload(
                    style_views=[
                        _style_view("size", legs=[_style_leg("000016", "numerator")]),
                        _style_view("risk"),
                    ]
                )
            )
        view = _style_view("size")
        view.pop("ratio_patterns")
        parsed = ScenarioPathForecastContent.model_validate(
            _path_content_payload(style_views=[view, _style_view("risk")])
        )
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
                target_start_date=date(2026, 11, 2),
                target_end_date=date(2026, 11, 30),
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
        # 同一窗口的判断互相重叠，独立样本只保留最早一条
        assert size["independent_scored"] == 1 and size["independent_hit_rate_pct"] == 100.0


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
        horizon = MagicMock()
        horizon.horizon_id = "h1"
        horizon.horizon_key = "next_month"
        horizon.target_start_date = date(2026, 11, 23)
        horizon.target_end_date = date(2026, 11, 30)
        horizon.direction = "bullish"
        horizon.direction_probability_pct = 60.0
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


class TestForecastContextFile:
    """context 只含纯技术特征；validate 可复用 context 文件，publish 仍重新生成。"""

    _AS_OF = date(2026, 12, 4)

    def _context_service(self) -> MarketForecastService:
        from quant_etf_api.domain.technical.weekly import DailyBarInput
        from quant_etf_api.services.market_feature_service import MarketFeatureService

        service = MarketForecastService(MagicMock())
        report = MagicMock()
        report.report_date = self._AS_OF
        report.report_id = "report-1"
        report.revision_no = 1
        report.fact_snapshot_hash = "fact-1"
        report.readiness_status = "ready"
        report.content_json = {"warnings": []}
        service._daily_repo = MagicMock()
        service._daily_repo.latest_published.return_value = report
        service._daily_repo.future_trading_dates.return_value = _path_dates()
        service._features = MagicMock()
        service._features.feature_snapshot_hash.side_effect = (
            MarketFeatureService.feature_snapshot_hash
        )
        # 快照行带出全部全市场与指数特征，context 必须裁掉非技术项
        service._features.current_snapshot.return_value = {
            "000001": {
                "market.advance_ratio_pct": 55.0,
                "market.sentiment_score": 61.0,
                "market.main_net_inflow_billion": -120.0,
                "market.option_pcr": 0.9,
                "market.if_basis": -12.0,
                "index.close": 3618.69,
                "index.return_20d": 1.2,
                "index.valuation_percentile": 70.0,
                'factor.rsi.{"period":14}': 52.0,
                'factor.trend_regime.{"output":"trend_strength","period":60}': 0.31,
                'factor.trend_regime.{"output":"range_strength","period":60}': 0.62,
            }
        }
        days = [self._AS_OF - timedelta(days=offset) for offset in range(200, -1, -1)]
        service._primary_bars = MagicMock(  # type: ignore[method-assign]
            return_value=[
                DailyBarInput(
                    trade_date=day,
                    open=3600.0,
                    high=3620.0,
                    low=3590.0,
                    close=3600.0 + index % 7,
                    turnover=4e11,
                )
                for index, day in enumerate(day for day in days if day.weekday() < 5)
            ]
        )
        service._base_rates = MagicMock(return_value=[])  # type: ignore[method-assign]
        service._technical_structure = MagicMock(  # type: ignore[method-assign]
            return_value={"overlay": None, "gaps": [], "td_sequential": None, "errors": []}
        )
        service._prior_path_forecast = MagicMock(return_value=None)  # type: ignore[method-assign]
        service._style_pairs = MagicMock(  # type: ignore[method-assign]
            return_value=[{"pair_key": "size", "last_ratio": 0.4, "prior_view": None}]
        )
        return service

    def test_features_are_technical_only(self) -> None:
        context = self._context_service().context(self._AS_OF)
        assert set(context.features["000001"]) == {
            "market.advance_ratio_pct",
            "index.return_20d",
            'factor.rsi.{"period":14}',
            'factor.trend_regime.{"output":"trend_strength","period":60}',
            'factor.trend_regime.{"output":"range_strength","period":60}',
        }
        catalog = {f"{item.source}.{item.key}" for item in context.feature_catalog}
        assert "index.valuation_percentile" not in catalog
        assert "market.sentiment_score" not in catalog

    def test_trend_regime_feature_matches_base_rate_dimension(self) -> None:
        """context 的趋势强度特征与历史基率的趋势分档同口径，横盘强度同窗口一并提供。"""
        from quant_etf_api.services.market_forecast_service import (
            _BASE_RATE_DIMENSIONS,
            _STANDARD_FEATURE_KEYS,
        )

        trend_key = next(
            item.feature_key for item in _BASE_RATE_DIMENSIONS if item.name == "trend_strength_60"
        )
        assert trend_key in _STANDARD_FEATURE_KEYS
        assert 'factor.trend_regime.{"output":"range_strength","period":60}' in (
            _STANDARD_FEATURE_KEYS
        )

    def test_context_file_roundtrip_and_tamper(self) -> None:
        service = self._context_service()
        context = service.context(self._AS_OF)
        reloaded = MarketForecastContext.model_validate(context.model_dump(mode="json"))
        service.check_context_file(reloaded)
        reloaded.recent_bars[-1]["close"] = 3700.0
        with pytest.raises(ValueError, match="哈希不一致"):
            service.check_context_file(reloaded)

    def test_validate_with_context_file_skips_rebuild(self) -> None:
        service = MarketForecastService(MagicMock())
        service.context = MagicMock(side_effect=AssertionError)  # type: ignore[method-assign]
        content = ScenarioPathForecastContent.model_validate(_path_content_payload())
        assert service.validate_content(content, _path_context()).daily_report_id == "report-1"
        with pytest.raises(ValueError, match="基准日"):
            service.validate_content(content, _path_context(as_of_trade_date=date(2026, 12, 3)))

    @pytest.mark.parametrize(
        ("source", "key"),
        [
            ("index", "valuation_percentile"),
            ("market", "main_net_inflow_billion"),
            ("market", "option_pcr"),
            ("market", "if_basis"),
            ("market", "sentiment_score"),
        ],
    )
    def test_invalidation_rule_rejects_non_technical_feature(self, source: str, key: str) -> None:
        payload = _path_content_payload()
        payload["invalidation_rules"][0]["conditions"][0]["feature"] = {
            "source": source,
            "key": key,
            "params": {},
        }
        service = MarketForecastService(MagicMock())
        with pytest.raises(ValueError, match="只能引用价格、成交与技术指标"):
            service.validate_content(
                ScenarioPathForecastContent.model_validate(payload), _path_context()
            )

    def test_cli_validate_accepts_context_file(self) -> None:
        from quant_etf_api.cli import _build_parser

        args = _build_parser().parse_args(
            ["personal-forecast", "validate", "--file", "f.json", "--context", "c.json"]
        )
        assert args.context == "c.json"
        args = _build_parser().parse_args(["personal-forecast", "publish", "--file", "f.json"])
        assert not hasattr(args, "context")
