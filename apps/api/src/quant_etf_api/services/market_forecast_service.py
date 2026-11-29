"""个人市场预测的上下文、验证、发布、查询与到期结算。"""

from __future__ import annotations

import hashlib
import json
from datetime import date
from typing import Any
from uuid import uuid4

from sqlalchemy.orm import Session

from quant_etf_api.domain.research.market_experience import (
    ExperienceOutcome,
    outcome_matches,
    outcome_value,
)
from quant_etf_api.domain.research.market_forecast import (
    ExperienceAdjustment,
    HORIZON_DAYS,
    clamp_probability,
    resolve_forecast_outcome,
    return_metrics,
    validate_experience_adjustments,
)
from quant_etf_api.infra.db.models.market_research import (
    MarketExperienceCaseModel,
    MarketForecastHorizonModel,
    MarketForecastOutcomeModel,
    MarketForecastRevisionModel,
    MarketForecastRunModel,
)
from quant_etf_api.infra.db.repositories.daily_report import DailyReportRepository
from quant_etf_api.infra.db.repositories.index_daily_bar import IndexDailyBarRepository
from quant_etf_api.infra.db.repositories.market_research import (
    MarketExperienceRepository,
    MarketForecastRepository,
)
from quant_etf_api.infra.time import utcnow_aware
from quant_etf_api.schemas.market_research import (
    ExperienceEvaluation,
    ExperienceRuleV1,
    ForecastRevision,
    ForecastOutcomeView,
    MarketForecastContent,
    MarketForecastContext,
    MarketForecastDetail,
    MarketForecastHistoryItem,
    MarketForecastHistoryResponse,
    MarketForecastListResponse,
    MarketForecastSummary,
)
from quant_etf_api.services.market_experience_service import MarketExperienceService
from quant_etf_api.services.market_feature_service import MarketFeatureService

_CORE_INDEX_CODES = ("000300", "000905", "000852", "000688")
_STANDARD_FEATURE_REFS: list[dict[str, Any]] = [
    {"source": "market", "key": "sentiment_score", "params": {}},
    {"source": "market", "key": "advance_ratio_pct", "params": {}},
    {"source": "market", "key": "median_change_pct", "params": {}},
    {"source": "market", "key": "turnover_billion", "params": {}},
    {"source": "market", "key": "turnover_vs_20d_pct", "params": {}},
    {"source": "market", "key": "limit_up", "params": {}},
    {"source": "market", "key": "limit_down", "params": {}},
    {"source": "market", "key": "main_net_inflow_billion", "params": {}},
    {"source": "market", "key": "option_pcr", "params": {}},
    {"source": "market", "key": "if_basis", "params": {}},
    {"source": "index", "key": "return_1d", "params": {}},
    {"source": "index", "key": "return_5d", "params": {}},
    {"source": "index", "key": "return_20d", "params": {}},
    {"source": "index", "key": "return_60d", "params": {}},
    {"source": "index", "key": "valuation_percentile", "params": {}},
    {"source": "index", "key": "rolling_low_distance_252d", "params": {}},
    {"source": "factor", "key": "sma", "params": {"period": 20}},
    {"source": "factor", "key": "sma", "params": {"period": 60}},
    {"source": "factor", "key": "rsi", "params": {"period": 14}},
    {
        "source": "factor",
        "key": "macd",
        "params": {
            "fast_period": 12,
            "slow_period": 26,
            "signal_period": 9,
            "output": "hist",
        },
    },
    {
        "source": "factor",
        "key": "kdj",
        "params": {
            "period": 9,
            "k_smooth": 3,
            "d_smooth": 3,
            "output": "j",
        },
    },
    {"source": "factor", "key": "volatility", "params": {"period": 20}},
    {"source": "factor", "key": "volume_ratio", "params": {"period": 20}},
]


class MarketForecastError(ValueError):
    """预测上下文或内容校验失败。"""


class MarketForecastService:
    """编排个人预测从上下文到结算的完整生命周期。"""

    def __init__(self, db: Session) -> None:
        """初始化服务。"""
        self._db = db
        self._repo = MarketForecastRepository(db)
        self._experience_repo = MarketExperienceRepository(db)
        self._daily_repo = DailyReportRepository(db)
        self._bars = IndexDailyBarRepository(db)
        self._features = MarketFeatureService(db)
        self._experience = MarketExperienceService(db)

    def context(self, as_of_trade_date: date) -> MarketForecastContext:
        """构建生成预测所需的只读上下文。"""
        report = self._daily_repo.latest_published(as_of_trade_date)
        if report is None or report.report_date != as_of_trade_date:
            raise MarketForecastError(f"{as_of_trade_date} 没有可用的已发布日报")
        future_dates = {
            "next_day": self._horizon_end_date(as_of_trade_date, "next_day"),
            "next_week": self._horizon_end_date(as_of_trade_date, "next_week"),
            "next_month": self._horizon_end_date(as_of_trade_date, "next_month"),
            "next_year": self._horizon_end_date(as_of_trade_date, "next_year"),
        }
        cards = [
            self._experience.get_card(item.experience_id)
            for item in self._experience_repo.list_active_cards()
        ]
        details = [item for item in cards if item is not None]
        feature_refs = self._collect_feature_refs(details)
        features = self._features.current_snapshot(
            list(_CORE_INDEX_CODES), as_of_trade_date, feature_refs
        )
        evaluations: list[ExperienceEvaluation] = []
        for card in details:
            for horizon in card.horizons:
                current = self._experience.evaluate_on_date(
                    card.experience_id,
                    horizon_key=horizon,
                    trade_date=as_of_trade_date,
                )
                evaluations.append(
                    ExperienceEvaluation(
                        experience_id=card.experience_id,
                        title=card.title,
                        version=card.version,
                        maturity=card.maturity,
                        horizon_key=horizon,
                        trigger_state=current["trigger_state"],
                        trigger_values=current["trigger_values"],
                        applicable=card.applicability != "inactive",
                        suggested_max_adjustment_pct={
                            "observing": 0.0,
                            "candidate": 5.0,
                            "validated": 10.0,
                        }[card.maturity],
                    )
                )
        prior: list[dict[str, Any]] = []
        for horizon in HORIZON_DAYS:
            row = self._repo.latest_horizon(horizon, as_of_trade_date)
            if row is not None:
                prior.append(
                    {
                        "horizon_id": row.horizon_id,
                        "horizon_key": row.horizon_key,
                        "chain_id": row.chain_id,
                        "target_end_date": row.target_end_date.isoformat(),
                        "direction": row.direction,
                        "content": row.content_json,
                    }
                )
        library_payload = [
            {
                "experience_id": item.experience_id,
                "version": item.version,
                "title": item.title,
                "maturity": item.maturity,
            }
            for item in details
        ]
        library_hash = self._sha256_json(library_payload)
        feature_payload = {
            "features": features,
            "target_end_dates": {
                key: value.isoformat() for key, value in future_dates.items()
            },
        }
        return MarketForecastContext(
            as_of_trade_date=report.report_date,
            next_trade_date=future_dates["next_day"],
            target_end_dates=future_dates,
            daily_report_id=report.report_id,
            daily_report_revision_no=report.revision_no,
            fact_snapshot_hash=report.fact_snapshot_hash,
            readiness_status=report.readiness_status,
            data_cutoff=f"{report.report_date.isoformat()} 收盘",
            feature_snapshot_hash=self._features.feature_snapshot_hash(feature_payload),
            experience_library_hash=library_hash,
            features=features,
            experience_cards=details,
            experience_evaluations=evaluations,
            prior_horizons=prior,
            warnings=list((report.content_json or {}).get("warnings") or []),
        )

    def validate_content(self, content: MarketForecastContent) -> MarketForecastContext:
        """按当前数据库上下文校验预测内容。"""
        context = self.context(content.as_of_trade_date)
        if content.daily_report_id != context.daily_report_id:
            raise MarketForecastError("预测绑定的日报 ID 与当前发布版本不一致")
        if content.fact_snapshot_hash != context.fact_snapshot_hash:
            raise MarketForecastError("预测事实快照已过期，请重新生成 context")
        if content.feature_snapshot_hash != context.feature_snapshot_hash:
            raise MarketForecastError("预测特征快照已过期，请重新生成 context")
        if content.experience_library_hash != context.experience_library_hash:
            raise MarketForecastError("经验库在预测生成后发生变化，请重新生成 context")
        active_ids = {item.experience_id for item in context.experience_cards}
        evaluations = {
            (item.experience_id, item.horizon_key): item
            for item in context.experience_evaluations
        }
        prior_by_horizon = {
            item["horizon_key"]: item for item in context.prior_horizons
        }
        current_revisions = {
            item.horizon: item
            for item in content.revisions
            if item.forecast_id == content.forecast_id
        }
        for horizon in content.horizons:
            if horizon.target_start_date != content.as_of_trade_date:
                raise MarketForecastError(f"{horizon.label} 的预测起点必须是基准日")
            if horizon.target_end_date != context.target_end_dates[horizon.key]:
                raise MarketForecastError(f"{horizon.label} 的目标日期与交易日历不一致")
            snapshot_ids = [
                item.experience_id for item in horizon.experience_snapshots
            ]
            if len(snapshot_ids) != len(set(snapshot_ids)):
                raise MarketForecastError(f"{horizon.label} 存在重复经验卡快照")
            if set(snapshot_ids) != active_ids:
                raise MarketForecastError(f"{horizon.label} 未覆盖全部经验卡")
            adjustments = [
                ExperienceAdjustment(
                    experience_id=item.experience_id,
                    maturity=item.maturity,
                    triggered=item.triggered,
                    horizon_matches=horizon.key in item.horizons,
                    adjustment_pct=item.adjustment_pct,
                    applicable=item.applicable,
                )
                for item in horizon.experience_snapshots
            ]
            net = validate_experience_adjustments(adjustments)
            if abs(net - horizon.experience_adjustment_pct) > 0.01:
                raise MarketForecastError(f"{horizon.label} 经验净调整与经验快照不一致")
            expected_probability = clamp_probability(
                horizon.base_probability_pct + net
            )
            if abs(expected_probability - horizon.direction_probability_pct) > 0.01:
                raise MarketForecastError(f"{horizon.label} 方向概率与经验调整不一致")
            for snapshot in horizon.experience_snapshots:
                evaluated = evaluations.get((snapshot.experience_id, horizon.key))
                if evaluated is None:
                    continue
                if snapshot.triggered != (evaluated.trigger_state == "triggered"):
                    raise MarketForecastError(
                        f"{snapshot.experience_id} 在 {horizon.label} 的触发状态与上下文不一致"
                    )
                if snapshot.trigger_values != evaluated.trigger_values:
                    raise MarketForecastError(
                        f"{snapshot.experience_id} 在 {horizon.label} 的触发值被改写"
                    )
            prior = prior_by_horizon.get(horizon.key)
            if prior is None:
                if horizon.revision_action != "initiated":
                    raise MarketForecastError(f"{horizon.label} 首次预测必须使用 initiated")
            elif horizon.revision_action == "initiated":
                if horizon.previous_horizon_id is not None:
                    raise MarketForecastError(f"{horizon.label} 新链不能绑定旧周期 ID")
            else:
                if horizon.previous_horizon_id != prior["horizon_id"]:
                    raise MarketForecastError(f"{horizon.label} 未正确绑定上一判断")
                if horizon.chain_id != prior["chain_id"]:
                    raise MarketForecastError(f"{horizon.label} 延续判断不能切换判断链")
            revision = current_revisions.get(horizon.key)
            if revision is None:
                raise MarketForecastError(f"{horizon.label} 缺少本轮判断链事件")
            if revision.action != horizon.revision_action:
                raise MarketForecastError(f"{horizon.label} 判断链动作与周期内容不一致")
            if revision.target_date != horizon.target_end_date:
                raise MarketForecastError(f"{horizon.label} 判断链目标日期不一致")
        return context

    def publish(self, content: MarketForecastContent) -> MarketForecastDetail:
        """校验后发布不可变预测修订。"""
        self.validate_content(content)
        existing = self._repo.latest_published(
            content.as_of_trade_date, None
        )
        payload = content.model_dump(mode="json")
        content_hash = self._sha256_json(payload)
        if existing is not None and existing.content_hash == content_hash:
            detail = self.get_forecast(content.as_of_trade_date)
            if detail is None:
                raise MarketForecastError("幂等发布后无法读取预测")
            return detail
        revision_no = self._repo.next_revision(content.as_of_trade_date)
        self._repo.supersede_published(content.as_of_trade_date)
        run = MarketForecastRunModel(
            forecast_id=content.forecast_id,
            as_of_trade_date=content.as_of_trade_date,
            revision_no=revision_no,
            status="published",
            daily_report_id=content.daily_report_id,
            fact_snapshot_hash=content.fact_snapshot_hash,
            feature_snapshot_hash=content.feature_snapshot_hash,
            experience_library_hash=content.experience_library_hash,
            readiness_status=content.readiness_status,
            generator_version="personal-market-forecast/v1",
            payload_version=content.schema_version,
            generated_at=content.generated_at,
            verdict_title=content.verdict_title,
            content_json=payload,
            content_hash=content_hash,
        )
        self._repo.add_run(run)
        horizon_ids: dict[str, str] = {}
        for horizon in content.horizons:
            horizon_id = f"mfh_{uuid4().hex[:12]}"
            horizon_ids[horizon.key] = horizon_id
            self._repo.add_horizon(
                MarketForecastHorizonModel(
                    horizon_id=horizon_id,
                    forecast_id=content.forecast_id,
                    horizon_key=horizon.key,
                    chain_id=horizon.chain_id,
                    previous_horizon_id=horizon.previous_horizon_id,
                    target_start_date=horizon.target_start_date,
                    target_end_date=horizon.target_end_date,
                    direction=horizon.direction,
                    base_probability_pct=horizon.base_probability_pct,
                    experience_adjustment_pct=horizon.experience_adjustment_pct,
                    direction_probability_pct=horizon.direction_probability_pct,
                    conflict_flag=horizon.conflict_flag,
                    status="pending",
                    content_json=horizon.model_dump(mode="json"),
                )
            )
        for revision in content.revisions:
            horizon_id = horizon_ids.get(revision.horizon)
            if horizon_id is None:
                continue
            self._repo.add_revision(
                MarketForecastRevisionModel(
                    revision_id=revision.revision_id,
                    forecast_id=content.forecast_id,
                    horizon_id=horizon_id,
                    chain_id=self._chain_for(content, revision.horizon),
                    previous_horizon_id=revision.previous_revision_id,
                    action=revision.action,
                    title=revision.title,
                    reason=revision.reason,
                    is_branch_start=revision.is_branch_start,
                )
            )
        for horizon in content.horizons:
            horizon_id = horizon_ids[horizon.key]
            for snapshot in horizon.experience_snapshots:
                self._experience_repo.add_case(
                    MarketExperienceCaseModel(
                        case_id=f"mec_{uuid4().hex[:12]}",
                        experience_id=snapshot.experience_id,
                        version_no=snapshot.version,
                        forecast_horizon_id=horizon_id,
                        horizon_key=horizon.key,
                        occurrence_date=content.as_of_trade_date,
                        case_kind="prospective",
                        trigger_state=(
                            "triggered" if snapshot.triggered else "not_triggered"
                        ),
                        trigger_values=snapshot.trigger_values,
                        used_in_prediction=snapshot.used_in_prediction,
                        adjustment_pct=snapshot.adjustment_pct,
                        outcome_status=(
                            "pending" if snapshot.triggered else "not_triggered"
                        ),
                        outcome_values={},
                    )
                )
        try:
            self._repo.commit()
        except Exception:
            self._repo.rollback()
            raise
        detail = self.get_forecast(content.as_of_trade_date)
        if detail is None:
            raise MarketForecastError("预测发布后无法读取")
        return detail

    def resolve(self, as_of_trade_date: date) -> list[ForecastOutcomeView]:
        """结算截至指定交易日已到期的预测周期。"""
        results: list[ForecastOutcomeView] = []
        for horizon in self._repo.list_due_horizons(as_of_trade_date):
            content = horizon.content_json or {}
            primary = str(content.get("primary_index_code") or "000300")
            rows = self._bars.find_by_code_date_range(
                primary, horizon.target_start_date, horizon.target_end_date
            )
            bars = {
                item.trade_date: float(item.close_price)
                for item in rows
                if item.close_price is not None
            }
            ordered = sorted(bars)
            if not ordered or ordered[0] > horizon.target_start_date:
                metrics = {
                    "end_return_pct": None,
                    "max_return_pct": None,
                    "min_return_pct": None,
                    "max_drawdown_pct": None,
                    "relative_return_pct": None,
                }
            else:
                close_values = [bars[item] for item in ordered]
                metrics = return_metrics(
                    close_values,
                    start_index=0,
                    horizon_days=len(close_values) - 1,
                )
            outcome = resolve_forecast_outcome(
                direction=horizon.direction,
                direction_probability_pct=horizon.direction_probability_pct,
                expected_return_low_pct=content.get("expected_return_low_pct"),
                expected_return_high_pct=content.get("expected_return_high_pct"),
                metrics=metrics,
                invalidated=horizon.status == "invalidated",
            )
            row = MarketForecastOutcomeModel(
                outcome_id=f"mfo_{uuid4().hex[:12]}",
                horizon_id=horizon.horizon_id,
                result_status=outcome.result_status,
                actual_return_pct=outcome.actual_return_pct,
                max_return_pct=outcome.max_return_pct,
                min_return_pct=outcome.min_return_pct,
                max_drawdown_pct=outcome.max_drawdown_pct,
                relative_return_pct=outcome.relative_return_pct,
                direction_hit=outcome.direction_hit,
                range_hit=outcome.range_hit,
                brier_score=outcome.brier_score,
                metrics_json={
                    key: value for key, value in metrics.items()
                },
            )
            self._repo.add_outcome(row)
            horizon.status = outcome.result_status
            self._resolve_experience_cases(horizon)
            self._db.flush()
            results.append(
                ForecastOutcomeView(
                    horizon_id=horizon.horizon_id,
                    horizon_key=horizon.horizon_key,
                    result_status=outcome.result_status,
                    actual_return_pct=outcome.actual_return_pct,
                    max_return_pct=outcome.max_return_pct,
                    min_return_pct=outcome.min_return_pct,
                    max_drawdown_pct=outcome.max_drawdown_pct,
                    relative_return_pct=outcome.relative_return_pct,
                    direction_hit=outcome.direction_hit,
                    range_hit=outcome.range_hit,
                    brier_score=outcome.brier_score,
                    resolved_at=utcnow_aware(),
                )
            )
        self._repo.commit()
        return results

    def list_forecasts(self, limit: int = 30) -> MarketForecastListResponse:
        """返回预测列表摘要。"""
        return MarketForecastListResponse(
            items=[self._to_summary(item) for item in self._repo.list_runs(limit)]
        )

    def get_forecast(
        self,
        as_of_trade_date: date,
        revision_no: int | None = None,
    ) -> MarketForecastDetail | None:
        """读取预测详情。"""
        row = self._repo.latest_published(as_of_trade_date, revision_no)
        if row is None:
            return None
        content = MarketForecastContent.model_validate(row.content_json)
        outcomes = [
            ForecastOutcomeView(
                horizon_id=item.horizon_id,
                horizon_key=self._horizon_key(item.horizon_id),
                result_status=item.result_status,
                actual_return_pct=item.actual_return_pct,
                max_return_pct=item.max_return_pct,
                min_return_pct=item.min_return_pct,
                max_drawdown_pct=item.max_drawdown_pct,
                relative_return_pct=item.relative_return_pct,
                direction_hit=item.direction_hit,
                range_hit=item.range_hit,
                brier_score=item.brier_score,
                resolved_at=item.resolved_at,
            )
            for item in self._repo.list_outcomes(row.forecast_id)
        ]
        revisions = self._full_revision_chain(row)
        content = content.model_copy(update={"revisions": revisions})
        return MarketForecastDetail(
            **self._to_summary(row).model_dump(),
            content=content,
            revisions=revisions,
            outcomes=outcomes,
        )

    def history(
        self,
        as_of_trade_date: date,
        horizon_key: str,
        limit: int = 30,
    ) -> MarketForecastHistoryResponse:
        """返回指定日期所在周期的连续判断链。"""
        run = self._repo.latest_published(as_of_trade_date)
        if run is None:
            raise LookupError(f"{as_of_trade_date} 没有已发布预测")
        current = next(
            (
                item
                for item in self._repo.list_horizons(run.forecast_id)
                if item.horizon_key == horizon_key
            ),
            None,
        )
        if current is None:
            raise LookupError(f"预测 {run.forecast_id} 缺少周期 {horizon_key}")
        items: list[MarketForecastHistoryItem] = []
        for horizon in self._repo.list_chain_horizons(current.chain_id, limit):
            forecast = self._repo.get_run(horizon.forecast_id)
            if forecast is None:
                continue
            content = horizon.content_json or {}
            items.append(
                MarketForecastHistoryItem(
                    horizon_id=horizon.horizon_id,
                    forecast_id=horizon.forecast_id,
                    as_of_trade_date=forecast.as_of_trade_date,
                    target_end_date=horizon.target_end_date,
                    direction=horizon.direction,
                    direction_probability_pct=horizon.direction_probability_pct,
                    revision_action=content.get("revision_action", "continued"),
                    result_status=horizon.status,
                    headline=str(content.get("headline") or "历史判断"),
                )
            )
        return MarketForecastHistoryResponse(items=items)

    def _resolve_experience_cases(self, horizon: MarketForecastHorizonModel) -> None:
        """结算与预测周期关联的全部经验快照。"""
        cases = (
            self._db.query(MarketExperienceCaseModel)
            .filter(MarketExperienceCaseModel.forecast_horizon_id == horizon.horizon_id)
            .all()
        )
        for case in cases:
            if case.trigger_state != "triggered":
                case.outcome_status = "not_triggered"
                case.resolved_at = utcnow_aware()
                continue
            version = self._experience_repo.get_version(
                case.experience_id, case.version_no
            )
            if version is None or not version.rule_json:
                case.outcome_status = "unscorable"
                case.resolved_at = utcnow_aware()
                continue
            rule = ExperienceRuleV1.model_validate(version.rule_json)
            outcome_spec = next(
                (item for item in rule.outcomes if item.horizon_key == case.horizon_key),
                None,
            )
            if outcome_spec is None:
                case.outcome_status = "unscorable"
                case.resolved_at = utcnow_aware()
                continue
            domain_outcome = ExperienceOutcome(
                horizon_key=outcome_spec.horizon_key,
                horizon_days=outcome_spec.horizon_days,
                metric=outcome_spec.metric,
                operator=outcome_spec.operator,
                threshold=outcome_spec.threshold,
                benchmark_index_code=outcome_spec.benchmark_index_code,
            )
            rows = self._bars.find_by_code_date_range(
                rule.index_code,
                case.occurrence_date,
                horizon.target_end_date,
            )
            closes = [float(item.close_price) for item in rows if item.close_price is not None]
            value = outcome_value(closes, 0, domain_outcome)
            case.outcome_values = {"metric": outcome_spec.metric, "value": value}
            case.outcome_status = (
                "unscorable"
                if value is None
                else "hit"
                if outcome_matches(value, domain_outcome)
                else "miss"
            )
            case.resolved_at = utcnow_aware()

    def _full_revision_chain(self, row: MarketForecastRunModel) -> list[ForecastRevision]:
        """读取当前四个周期所在链的完整判断事件。"""
        result: list[ForecastRevision] = []
        seen: set[str] = set()
        for current in self._repo.list_horizons(row.forecast_id):
            for horizon in self._repo.list_chain_horizons(current.chain_id, 30):
                revision = self._repo.get_revision_for_horizon(horizon.horizon_id)
                if revision is None or revision.revision_id in seen:
                    continue
                seen.add(revision.revision_id)
                forecast = self._repo.get_run(horizon.forecast_id)
                if forecast is None:
                    continue
                result.append(
                    ForecastRevision(
                        revision_id=revision.revision_id,
                        forecast_id=revision.forecast_id,
                        horizon=horizon.horizon_key,
                        trade_date=forecast.as_of_trade_date,
                        target_date=horizon.target_end_date,
                        action=revision.action,
                        title=revision.title,
                        reason=revision.reason,
                        previous_revision_id=revision.previous_horizon_id,
                        is_branch_start=revision.is_branch_start,
                    )
                )
        return sorted(result, key=lambda item: (item.trade_date, item.revision_id))

    def _horizon_end_date(self, as_of: date, horizon: str) -> date:
        days = HORIZON_DAYS[horizon]
        dates = self._daily_repo.future_trading_dates(as_of, days)
        if len(dates) < days:
            raise MarketForecastError("交易日历不足以计算全部预测周期")
        return dates[-1]

    @staticmethod
    def _collect_feature_refs(cards: list[Any]) -> list[dict[str, Any]]:
        refs = [dict(item) for item in _STANDARD_FEATURE_REFS]
        seen = {
            MarketFeatureService.feature_key(item)
            for item in refs
        }
        for card in cards:
            rule = card.rule
            if rule is None:
                continue
            for condition in rule.trigger.conditions:
                ref = condition.feature.model_dump(mode="json")
                key = MarketFeatureService.feature_key(ref)
                if key not in seen:
                    refs.append(ref)
                    seen.add(key)
        return refs

    @staticmethod
    def _sha256_json(payload: Any) -> str:
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    @staticmethod
    def _to_summary(row: MarketForecastRunModel) -> MarketForecastSummary:
        return MarketForecastSummary(
            forecast_id=row.forecast_id,
            as_of_trade_date=row.as_of_trade_date,
            revision_no=row.revision_no,
            status=row.status,
            readiness_status=row.readiness_status,
            verdict_title=row.verdict_title,
            generated_at=row.generated_at,
            published_at=row.published_at,
        )

    @staticmethod
    def _chain_for(content: MarketForecastContent, horizon_key: str) -> str:
        horizon = next(item for item in content.horizons if item.key == horizon_key)
        return horizon.chain_id

    def _horizon_key(self, horizon_id: str) -> str:
        row = self._repo.get_horizon(horizon_id)
        if row is None:
            raise MarketForecastError(f"预测周期 {horizon_id} 不存在")
        return row.horizon_key

    def _horizon_target(self, horizon_id: str) -> date:
        row = self._repo.get_horizon(horizon_id)
        if row is None:
            raise MarketForecastError(f"预测周期 {horizon_id} 不存在")
        return row.target_end_date
