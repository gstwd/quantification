"""个人经验卡的创建、历史分析、证据汇总与人工成熟度管理。"""

from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy.orm import Session

from quant_etf_api.domain.research.market_experience import (
    ExperienceCaseResult,
    ExperienceCondition as DomainCondition,
    ExperienceOutcome as DomainOutcome,
    ExperienceRule as DomainRule,
    ExperienceTrigger as DomainTrigger,
    PromotionThresholds,
    assess_promotion,
    outcome_matches,
    outcome_value,
    select_independent_events,
    summarize_evidence,
)
from quant_etf_api.infra.db.models.market_research import (
    MarketExperienceCardModel,
    MarketExperienceCaseModel,
    MarketExperiencePromotionModel,
    MarketExperienceVersionModel,
)
from quant_etf_api.infra.db.repositories.index_daily_bar import IndexDailyBarRepository
from quant_etf_api.infra.db.repositories.market_research import MarketExperienceRepository
from quant_etf_api.infra.time import today_cn, utcnow_aware
from quant_etf_api.schemas.market_research import (
    ExperienceAnalysisResult,
    ExperienceCardDetail,
    ExperienceCardDraft,
    ExperienceCardListResponse,
    ExperienceCardSummary,
    ExperienceCaseView,
    ExperienceEvidence,
    ExperienceMaturityEvent,
    ExperienceRuleV1,
    ExperienceVersionView,
    PromotionAssessmentView,
)
from quant_etf_api.services.market_feature_service import MarketFeatureService
from quant_etf_api.services.period_config import load_period_boundaries


class MarketExperienceError(ValueError):
    """经验卡业务校验失败。"""


class MarketExperienceService:
    """编排经验卡的确定性分析与不可变版本写入。"""

    def __init__(self, db: Session) -> None:
        """初始化服务。"""
        self._db = db
        self._repo = MarketExperienceRepository(db)
        self._features = MarketFeatureService(db)
        self._bars = IndexDailyBarRepository(db)
        self._periods = load_period_boundaries()

    def list_cards(
        self,
        *,
        maturity: str | None = None,
        horizon: str | None = None,
        limit: int = 100,
    ) -> ExperienceCardListResponse:
        """返回经验卡列表。"""
        rows = self._repo.list_cards(maturity=maturity, horizon=horizon, limit=limit)
        return ExperienceCardListResponse(
            items=[self._to_summary(row) for row in rows]
        )

    def get_card(self, experience_id: str) -> ExperienceCardDetail | None:
        """返回经验卡完整详情。"""
        card = self._repo.get_card(experience_id)
        version = self._repo.get_version(experience_id)
        if card is None or version is None:
            return None
        summary = self._to_summary(card)
        promotions = self._repo.list_promotions(experience_id)
        cases = self._repo.list_cases(experience_id, version.version_no, limit=100)
        return ExperienceCardDetail(
            **summary.model_dump(),
            versions=[
                ExperienceVersionView(
                    version=item.version_no,
                    date=item.created_at.date(),
                    summary=item.change_summary,
                    content_hash=item.content_hash,
                )
                for item in self._repo.list_versions(experience_id)
            ],
            maturity_events=[
                ExperienceMaturityEvent(
                    date=item.created_at.date(),
                    from_maturity=item.from_maturity,
                    to_maturity=item.to_maturity,
                    reason=item.reason,
                    approved_by=item.approved_by,
                )
                for item in promotions
            ],
            recent_cases=[self._to_case_view(item) for item in cases],
        )

    def analyze(
        self,
        rule: ExperienceRuleV1,
        *,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> ExperienceAnalysisResult:
        """执行只读历史分析并返回证据与案例。"""
        domain_rule = self._domain_rule(rule)
        analysis_start = start_date or self._periods.research_start
        analysis_end = end_date or today_cn()
        if analysis_end < analysis_start:
            raise MarketExperienceError("分析结束日期不能早于开始日期")
        max_horizon = max(item.horizon_days for item in domain_rule.outcomes)
        feature_end = min(today_cn(), analysis_end + timedelta(days=max_horizon * 3))
        refs = [
            item.feature.model_dump()
            for item in rule.trigger.conditions
        ]
        dates, rows, closes = self._features.build_feature_series(
            index_code=domain_rule.index_code,
            start_date=analysis_start,
            end_date=feature_end,
            feature_refs=refs,
        )
        trigger = DomainTrigger(
            logic=rule.trigger.logic,
            lookback_days=rule.trigger.lookback_days,
            minimum_days=rule.trigger.minimum_days,
            conditions=tuple(
                DomainCondition(
                    feature=self._features.feature_key(item.feature.model_dump()),
                    operator=item.operator,
                    threshold=item.threshold,
                )
                for item in rule.trigger.conditions
            ),
        )
        flags = self._features.evaluate_trigger_series(rows, trigger)
        event_indexes = select_independent_events(dates, flags, domain_rule.cooldown_days)
        benchmarks = self._benchmark_closes(domain_rule, dates)
        all_cases: list[ExperienceCaseResult] = []
        view_cases: list[ExperienceCaseView] = []
        for outcome in domain_rule.outcomes:
            for index in event_indexes:
                occurrence = dates[index]
                if occurrence > analysis_end:
                    continue
                value = outcome_value(
                    closes,
                    index,
                    outcome,
                    benchmark_closes=(
                        benchmarks.get(outcome.benchmark_index_code)
                        if outcome.benchmark_index_code
                        else None
                    ),
                )
                segment = self._segment_for(occurrence)
                status = (
                    "unscorable"
                    if value is None
                    else "hit"
                    if outcome_matches(value, outcome)
                    else "miss"
                )
                trigger_values = {
                    condition.feature: rows[index].get(condition.feature)
                    for condition in trigger.conditions
                }
                case = ExperienceCaseResult(
                    occurrence_date=occurrence,
                    horizon_key=outcome.horizon_key,
                    segment=segment,
                    outcome_status=status,
                    trigger_values=trigger_values,
                    outcome_metric=outcome.metric,
                    outcome_value=value,
                )
                all_cases.append(case)
                view_cases.append(
                    ExperienceCaseView(
                        case_id=f"preview-{uuid4().hex[:12]}",
                        version_no=1,
                        horizon_key=outcome.horizon_key,
                        occurrence_date=occurrence,
                        case_kind="history",
                        trigger_state="triggered",
                        used_in_prediction=False,
                        adjustment_pct=0.0,
                        outcome_status=status,
                        trigger_values=trigger_values,
                        outcome_values={
                            "metric": outcome.metric,
                            "value": value,
                            "segment": segment,
                        },
                    )
                )
        baseline = (
            self._baseline_rate(domain_rule, dates, closes, benchmarks, analysis_end)
            if domain_rule.outcomes
            else 0.0
        )
        evidence = summarize_evidence(all_cases, baseline_rate_pct=baseline)
        assessment = assess_promotion(current="observing", evidence=evidence)
        recommendation = assessment.recommended if assessment.eligible else "observing"
        reasons = [
            "历史分析只产生观察证据，正式晋升仍需人工确认。",
            *assessment.reasons,
        ]
        return ExperienceAnalysisResult(
            rule=rule,
            evidence=self._evidence_view(evidence),
            cases=sorted(view_cases, key=lambda item: item.occurrence_date),
            baseline_rate_pct=round(baseline, 2),
            supported=bool(all_cases),
            recommendation=recommendation,
            reasons=reasons,
        )

    def publish(self, draft: ExperienceCardDraft) -> ExperienceCardDetail:
        """发布新经验卡或生成新的不可变版本。"""
        horizons = [item.key for item in draft.rule.outcomes] if draft.rule else draft.horizons
        if set(draft.horizons) != set(horizons):
            raise MarketExperienceError("horizons 必须与规则结果周期一致")
        analysis = (
            self.analyze(draft.rule, start_date=self._periods.research_start, end_date=today_cn())
            if draft.rule
            else None
        )
        existing = (
            self._repo.get_card(draft.experience_id)
            if draft.experience_id
            else None
        )
        now = utcnow_aware()
        if existing is None:
            experience_id = draft.experience_id or f"exp_{uuid4().hex[:12]}"
            if self._repo.get_card(experience_id) is not None:
                raise MarketExperienceError(f"经验卡 {experience_id} 已存在")
            version_no = 1
            card = MarketExperienceCardModel(
                experience_id=experience_id,
                title=draft.title,
                current_version_no=version_no,
                maturity="observing",
                applicability=draft.applicability,
                horizons=draft.horizons,
                scope=draft.scope,
                tags=draft.tags,
                created_by=draft.created_by,
            )
            self._repo.add_card(card)
        else:
            experience_id = existing.experience_id
            version_no = self._repo.next_version_no(experience_id)
            previous = existing.maturity
            existing.title = draft.title
            existing.current_version_no = version_no
            existing.maturity = "observing"
            existing.applicability = draft.applicability
            existing.horizons = draft.horizons
            existing.scope = draft.scope
            existing.tags = draft.tags
            existing.updated_at = now
            if previous != "observing":
                self._repo.add_promotion(
                    MarketExperiencePromotionModel(
                        promotion_id=f"mpe_{uuid4().hex[:12]}",
                        experience_id=experience_id,
                        version_no=version_no,
                        from_maturity=previous,
                        to_maturity="observing",
                        evidence_json={},
                        reason="语义版本变更，前瞻样本从零开始",
                        approved_by="system:revision",
                    )
                )
        evidence = analysis.evidence if analysis else ExperienceEvidence()
        version = MarketExperienceVersionModel(
            version_id=f"mev_{uuid4().hex[:12]}",
            experience_id=experience_id,
            version_no=version_no,
            raw_insight=draft.raw_insight,
            current_rule=draft.current_rule,
            rule_json=draft.rule.model_dump(mode="json") if draft.rule else None,
            trigger_conditions=draft.trigger_conditions,
            outcome_definition=draft.outcome_definition,
            historical_logic=draft.historical_logic,
            counterexamples=draft.counterexamples,
            future_factor_candidates=draft.future_factor_candidates,
            evidence_snapshot_json=evidence.model_dump(mode="json"),
            change_summary=draft.change_summary,
            content_hash=self._content_hash(draft),
            created_by=draft.created_by,
        )
        self._repo.add_version(version)
        if analysis is not None:
            for case in analysis.cases:
                self._repo.add_case(
                    MarketExperienceCaseModel(
                        case_id=f"mec_{uuid4().hex[:12]}",
                        experience_id=experience_id,
                        version_no=version_no,
                        forecast_horizon_id=None,
                        horizon_key=case.horizon_key,
                        occurrence_date=case.occurrence_date,
                        case_kind="history",
                        trigger_state=case.trigger_state,
                        trigger_values=case.trigger_values,
                        used_in_prediction=False,
                        adjustment_pct=0.0,
                        outcome_status=case.outcome_status,
                        outcome_values=case.outcome_values,
                        resolved_at=(
                            None
                            if case.outcome_status == "pending"
                            else utcnow_aware()
                        ),
                    )
                )
        try:
            self._repo.commit()
        except Exception:
            self._repo.rollback()
            raise
        detail = self.get_card(experience_id)
        if detail is None:
            raise MarketExperienceError("经验卡发布后无法读取")
        return detail

    def assess(self, experience_id: str) -> PromotionAssessmentView:
        """评估当前版本的晋升资格，不自动改变成熟度。"""
        card = self._require_card(experience_id)
        version = self._require_current_version(experience_id)
        cases = self._repo.list_cases(
            experience_id, version.version_no, limit=10000
        )
        baseline = float(
            (version.evidence_snapshot_json or {}).get("baseline_rate_pct", 0.0)
        )
        domain_cases = [
            ExperienceCaseResult(
                occurrence_date=item.occurrence_date,
                horizon_key=item.horizon_key,
                segment=(
                    "prospective"
                    if item.case_kind == "prospective"
                    else self._segment_for(item.occurrence_date)
                ),
                outcome_status=item.outcome_status,
                trigger_values=item.trigger_values,
            )
            for item in cases
            if item.outcome_status != "pending"
        ]
        evidence = summarize_evidence(domain_cases, baseline_rate_pct=baseline)
        assessment = assess_promotion(
            current=card.maturity,
            evidence=evidence,
            thresholds=PromotionThresholds(),
        )
        return PromotionAssessmentView(
            experience_id=experience_id,
            current=card.maturity,
            recommended=assessment.recommended,
            eligible=assessment.eligible,
            reasons=list(assessment.reasons),
            evidence=self._evidence_view(evidence),
        )

    def evaluate_on_date(
        self,
        experience_id: str,
        *,
        horizon_key: str,
        trade_date: date,
    ) -> dict[str, Any]:
        """计算经验卡在指定交易日和周期的当前触发状态。

        Args:
            experience_id: 经验卡 ID。
            horizon_key: 预测周期。
            trade_date: 数据截止交易日。

        Returns:
            包含 trigger_state、trigger_values 和 rule_applied 的映射。
        """
        self._require_card(experience_id)
        version = self._require_current_version(experience_id)
        rule = (
            ExperienceRuleV1.model_validate(version.rule_json)
            if version.rule_json
            else None
        )
        if rule is None or horizon_key not in {
            item.horizon_key for item in rule.outcomes
        }:
            return {
                "trigger_state": "unexpressed",
                "trigger_values": {},
                "rule_applied": False,
            }
        domain_rule = self._domain_rule(rule)
        start = trade_date - timedelta(days=max(20, domain_rule.trigger.lookback_days * 3))
        refs = [item.feature.model_dump() for item in rule.trigger.conditions]
        dates, rows, _closes = self._features.build_feature_series(
            index_code=domain_rule.index_code,
            start_date=start,
            end_date=trade_date,
            feature_refs=refs,
        )
        if not dates or dates[-1] != trade_date:
            return {
                "trigger_state": "not_triggered",
                "trigger_values": {},
                "rule_applied": True,
            }
        flags = self._features.evaluate_trigger_series(rows, domain_rule.trigger)
        values = {
            condition.feature: rows[-1].get(condition.feature)
            for condition in domain_rule.trigger.conditions
        }
        return {
            "trigger_state": "triggered" if flags[-1] else "not_triggered",
            "trigger_values": values,
            "rule_applied": True,
        }

    def promote(
        self,
        experience_id: str,
        *,
        to_maturity: str,
        reason: str,
        approved_by: str,
    ) -> ExperienceCardDetail:
        """在人工确认后改变成熟度。"""
        card = self._require_card(experience_id)
        assessment = self.assess(experience_id)
        if to_maturity not in {"candidate", "validated"}:
            raise MarketExperienceError("promote 只能晋升到 candidate 或 validated")
        if not assessment.eligible or assessment.recommended != to_maturity:
            raise MarketExperienceError(
                f"当前证据不满足晋升到 {to_maturity}：" + "；".join(assessment.reasons)
            )
        previous = card.maturity
        card.maturity = to_maturity
        card.updated_at = utcnow_aware()
        self._repo.add_promotion(
            MarketExperiencePromotionModel(
                promotion_id=f"mpe_{uuid4().hex[:12]}",
                experience_id=experience_id,
                version_no=card.current_version_no,
                from_maturity=previous,
                to_maturity=to_maturity,
                evidence_json=assessment.evidence.model_dump(mode="json"),
                reason=reason,
                approved_by=approved_by,
            )
        )
        self._repo.commit()
        detail = self.get_card(experience_id)
        if detail is None:
            raise MarketExperienceError("晋升后无法读取经验卡")
        return detail

    def demote(
        self,
        experience_id: str,
        *,
        to_maturity: str,
        reason: str,
        approved_by: str,
    ) -> ExperienceCardDetail:
        """人工降级经验卡。"""
        card = self._require_card(experience_id)
        if to_maturity not in {"observing", "candidate"}:
            raise MarketExperienceError("demote 只能降级到 observing 或 candidate")
        rank = {"observing": 0, "candidate": 1, "validated": 2}
        if rank[to_maturity] >= rank[card.maturity]:
            raise MarketExperienceError("目标成熟度必须低于当前成熟度")
        previous = card.maturity
        card.maturity = to_maturity
        card.updated_at = utcnow_aware()
        self._repo.add_promotion(
            MarketExperiencePromotionModel(
                promotion_id=f"mpe_{uuid4().hex[:12]}",
                experience_id=experience_id,
                version_no=card.current_version_no,
                from_maturity=previous,
                to_maturity=to_maturity,
                evidence_json=self._current_evidence(experience_id),
                reason=reason,
                approved_by=approved_by,
            )
        )
        self._repo.commit()
        detail = self.get_card(experience_id)
        if detail is None:
            raise MarketExperienceError("降级后无法读取经验卡")
        return detail

    def retire(self, experience_id: str, *, reason: str, approved_by: str) -> ExperienceCardDetail:
        """人工退休经验卡；历史记录保留。"""
        card = self._require_card(experience_id)
        previous = card.maturity
        card.applicability = "inactive"
        card.retired_at = utcnow_aware()
        card.updated_at = utcnow_aware()
        self._repo.add_promotion(
            MarketExperiencePromotionModel(
                promotion_id=f"mpe_{uuid4().hex[:12]}",
                experience_id=experience_id,
                version_no=card.current_version_no,
                from_maturity=previous,
                to_maturity=previous,
                evidence_json=self._current_evidence(experience_id),
                reason=f"退休：{reason}",
                approved_by=approved_by,
            )
        )
        self._repo.commit()
        detail = self.get_card(experience_id)
        if detail is None:
            raise MarketExperienceError("退休后无法读取经验卡")
        return detail

    def _to_summary(self, card: MarketExperienceCardModel) -> ExperienceCardSummary:
        version = self._repo.get_version(card.experience_id)
        if version is None:
            raise MarketExperienceError(f"经验卡 {card.experience_id} 缺少版本")
        evidence = self._current_evidence(card.experience_id)
        return ExperienceCardSummary(
            experience_id=card.experience_id,
            title=card.title,
            version=card.current_version_no,
            maturity=card.maturity,
            applicability=card.applicability,
            horizons=list(card.horizons or []),
            scope=list(card.scope or []),
            horizon=self._horizon_text(card.horizons or []),
            raw_insight=version.raw_insight,
            current_rule=version.current_rule,
            rule=(
                ExperienceRuleV1.model_validate(version.rule_json)
                if version.rule_json
                else None
            ),
            trigger_conditions=list(version.trigger_conditions or []),
            outcome_definition=version.outcome_definition,
            historical_logic=version.historical_logic,
            counterexamples=list(version.counterexamples or []),
            future_factor_candidates=list(version.future_factor_candidates or []),
            evidence=evidence,
            tags=list(card.tags or []),
            updated_at=card.updated_at,
        )

    def _current_evidence(self, experience_id: str) -> ExperienceEvidence:
        version = self._require_current_version(experience_id)
        cases = self._repo.list_cases(experience_id, version.version_no, limit=10000)
        baseline = float(
            (version.evidence_snapshot_json or {}).get("baseline_rate_pct", 0.0)
        )
        domain_cases = [
            ExperienceCaseResult(
                occurrence_date=item.occurrence_date,
                horizon_key=item.horizon_key,
                segment=(
                    "prospective"
                    if item.case_kind == "prospective"
                    else self._segment_for(item.occurrence_date)
                ),
                outcome_status=item.outcome_status,
                trigger_values=item.trigger_values,
            )
            for item in cases
            if item.outcome_status != "pending"
        ]
        return self._evidence_view(
            summarize_evidence(domain_cases, baseline_rate_pct=baseline)
        )

    @staticmethod
    def _evidence_view(evidence: Any) -> ExperienceEvidence:
        return ExperienceEvidence(
            independent_cases=evidence.independent_cases,
            discovery_cases=evidence.discovery_cases,
            holdout_cases=evidence.holdout_cases,
            prospective_cases=evidence.prospective_cases,
            hits=evidence.hits,
            partial_hits=evidence.partial_hits,
            misses=evidence.misses,
            unscorable=evidence.unscorable,
            hit_rate_pct=evidence.hit_rate_pct,
            baseline_rate_pct=evidence.baseline_rate_pct,
            lift_pp=evidence.lift_pp,
            wilson_low_pct=evidence.wilson_low_pct,
            wilson_high_pct=evidence.wilson_high_pct,
            evaluation_period=(
                f"{evidence.independent_cases} independent cases"
            ),
            note=(
                f"discovery={evidence.discovery_cases}, holdout={evidence.holdout_cases}, "
                f"prospective={evidence.prospective_cases}"
            ),
        )

    @staticmethod
    def _to_case_view(case: MarketExperienceCaseModel) -> ExperienceCaseView:
        return ExperienceCaseView(
            case_id=case.case_id,
            version_no=case.version_no,
            horizon_key=case.horizon_key,
            occurrence_date=case.occurrence_date,
            case_kind=case.case_kind,
            trigger_state=case.trigger_state,
            used_in_prediction=case.used_in_prediction,
            adjustment_pct=case.adjustment_pct,
            outcome_status=case.outcome_status,
            trigger_values=case.trigger_values or {},
            outcome_values=case.outcome_values or {},
        )

    def _domain_rule(self, rule: ExperienceRuleV1) -> DomainRule:
        return DomainRule(
            index_code=rule.index_code,
            trigger=DomainTrigger(
                logic=rule.trigger.logic,
                lookback_days=rule.trigger.lookback_days,
                minimum_days=rule.trigger.minimum_days,
                conditions=tuple(
                    DomainCondition(
                        feature=self._features.feature_key(item.feature.model_dump()),
                        operator=item.operator,
                        threshold=item.threshold,
                    )
                    for item in rule.trigger.conditions
                ),
            ),
            outcomes=tuple(
                DomainOutcome(
                    horizon_key=item.horizon_key,
                    horizon_days=item.horizon_days,
                    metric=item.metric,
                    operator=item.operator,
                    threshold=item.threshold,
                    benchmark_index_code=item.benchmark_index_code,
                )
                for item in rule.outcomes
            ),
            cooldown_days=rule.cooldown_days,
        )

    def _benchmark_closes(
        self, rule: DomainRule, dates: list[date]
    ) -> dict[str, list[float] | None]:
        codes = {
            item.benchmark_index_code
            for item in rule.outcomes
            if item.benchmark_index_code
        }
        if not codes:
            return {}
        result: dict[str, list[float] | None] = {}
        for code in codes:
            if not code:
                continue
            rows = {
                item.trade_date: item.close_price
                for item in self._bars.find_by_code_date_range(code, dates[0], dates[-1])
            }
            result[code] = (
                None
                if any(item not in rows or rows[item] is None for item in dates)
                else [float(rows[item]) for item in dates]
            )
        return result

    def _baseline_rate(
        self,
        rule: DomainRule,
        dates: list[date],
        closes: list[float],
        benchmarks: dict[str, list[float] | None],
        analysis_end: date,
    ) -> float:
        hits = 0
        total = 0
        for outcome in rule.outcomes:
            last_index: int | None = None
            for index, occurrence in enumerate(dates):
                if occurrence > analysis_end:
                    break
                if last_index is not None and index - last_index < rule.cooldown_days:
                    continue
                last_index = index
                value = outcome_value(
                    closes,
                    index,
                    outcome,
                    benchmark_closes=(
                        benchmarks.get(outcome.benchmark_index_code)
                        if outcome.benchmark_index_code
                        else None
                    ),
                )
                if value is None:
                    continue
                total += 1
                hits += outcome_matches(value, outcome)
        return hits / total * 100.0 if total else 0.0

    def _segment_for(self, occurrence: date) -> str:
        if occurrence < date(2024, 1, 1):
            return "discovery"
        if occurrence < self._periods.validation_start:
            return "holdout"
        return "prospective"

    @staticmethod
    def _horizon_text(horizons: list[str]) -> str:
        labels = {
            "next_day": "下一交易日",
            "next_week": "未来一周",
            "next_month": "未来一个月",
            "next_year": "未来一年",
        }
        return " / ".join(labels.get(item, item) for item in horizons)

    @staticmethod
    def _content_hash(draft: ExperienceCardDraft) -> str:
        payload = draft.model_dump(mode="json", exclude={"experience_id"})
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def _require_card(self, experience_id: str) -> MarketExperienceCardModel:
        card = self._repo.get_card(experience_id)
        if card is None:
            raise LookupError(f"经验卡 {experience_id} 不存在")
        return card

    def _require_current_version(self, experience_id: str) -> MarketExperienceVersionModel:
        version = self._repo.get_version(experience_id)
        if version is None:
            raise LookupError(f"经验卡 {experience_id} 缺少当前版本")
        return version
