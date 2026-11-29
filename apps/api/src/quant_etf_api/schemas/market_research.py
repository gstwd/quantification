"""个人市场预测与经验卡的严格内容契约。"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from quant_etf_api.domain.research.market_experience import (
    ComparisonOperator,
    OutcomeMetric,
    TriggerLogic,
)
from quant_etf_api.domain.research.market_forecast import (
    ForecastDirection,
    ForecastHorizon,
    RevisionAction,
)
from quant_etf_api.schemas.types import UtcDatetime


class _StrictModel(BaseModel):
    """拒绝未知字段。"""

    model_config = ConfigDict(extra="forbid")


class ExperienceFeatureRef(_StrictModel):
    """经验条件引用的系统特征或因子。"""

    source: Literal["market", "index", "factor"]
    key: str
    params: dict[str, Any] = Field(default_factory=dict)


class ExperienceCondition(_StrictModel):
    """经验规则的特征条件。"""

    feature: ExperienceFeatureRef
    operator: ComparisonOperator
    threshold: float


class ExperienceTrigger(_StrictModel):
    """经验规则触发窗口。"""

    logic: TriggerLogic
    lookback_days: int = Field(ge=1, le=2520)
    minimum_days: int = Field(ge=1, le=2520)
    conditions: list[ExperienceCondition] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def _validate_window(self) -> "ExperienceTrigger":
        if self.minimum_days > self.lookback_days:
            raise ValueError("minimum_days 不能大于 lookback_days")
        return self


class ExperienceOutcome(_StrictModel):
    """经验规则的结果口径。"""

    horizon_key: ForecastHorizon
    horizon_days: Literal[1, 5, 20, 252]
    metric: OutcomeMetric
    operator: ComparisonOperator
    threshold: float
    benchmark_index_code: str | None = None

    @model_validator(mode="after")
    def _validate_benchmark(self) -> "ExperienceOutcome":
        expected_days = {
            "next_day": 1,
            "next_week": 5,
            "next_month": 20,
            "next_year": 252,
        }
        if expected_days[self.horizon_key] != self.horizon_days:
            raise ValueError("horizon_key 与 horizon_days 不匹配")
        if self.metric == "relative_end_return_pct" and not self.benchmark_index_code:
            raise ValueError("相对收益结果必须指定 benchmark_index_code")
        return self


class ExperienceRuleV1(_StrictModel):
    """经验卡的可执行规则。"""

    schema_version: Literal["experience_rule_v1"] = "experience_rule_v1"
    index_code: str
    trigger: ExperienceTrigger
    outcomes: list[ExperienceOutcome] = Field(min_length=1, max_length=4)
    cooldown_days: int = Field(ge=1, le=2520)

    @model_validator(mode="after")
    def _validate_horizons(self) -> "ExperienceRuleV1":
        keys = [item.horizon_key for item in self.outcomes]
        if len(keys) != len(set(keys)):
            raise ValueError("经验结果周期不能重复")
        return self


class ExperienceEvidence(_StrictModel):
    """经验卡证据摘要。"""

    independent_cases: int = 0
    discovery_cases: int = 0
    holdout_cases: int = 0
    prospective_cases: int = 0
    hits: int = 0
    partial_hits: int = 0
    misses: int = 0
    unscorable: int = 0
    hit_rate_pct: float = 0.0
    baseline_rate_pct: float = 0.0
    lift_pp: float = 0.0
    wilson_low_pct: float = 0.0
    wilson_high_pct: float = 0.0
    evaluation_period: str = ""
    note: str = ""


class ExperienceVersionView(_StrictModel):
    """经验卡版本摘要。"""

    version: int
    date: date
    summary: str
    content_hash: str


class ExperienceMaturityEvent(_StrictModel):
    """经验成熟度变化事件。"""

    date: date
    from_maturity: Literal["observing", "candidate", "validated"]
    to_maturity: Literal["observing", "candidate", "validated"]
    reason: str
    approved_by: str


class ExperienceCaseView(_StrictModel):
    """经验历史或前瞻案例。"""

    case_id: str
    version_no: int
    horizon_key: ForecastHorizon
    occurrence_date: date
    case_kind: Literal["history", "prospective"]
    trigger_state: Literal["triggered", "not_triggered", "partial", "unexpressed"]
    used_in_prediction: bool
    adjustment_pct: float
    outcome_status: Literal[
        "pending", "hit", "partial", "miss", "unscorable", "not_triggered"
    ]
    trigger_values: dict[str, float | None]
    outcome_values: dict[str, Any]


class ExperienceCardSummary(_StrictModel):
    """经验卡列表行；包含渲染卡片所需的当前版本内容。"""

    experience_id: str
    title: str
    version: int
    maturity: Literal["observing", "candidate", "validated"]
    applicability: Literal["active", "watch", "inactive"]
    horizons: list[ForecastHorizon]
    scope: list[str]
    horizon: str
    raw_insight: str
    current_rule: str
    rule: ExperienceRuleV1 | None = None
    trigger_conditions: list[str]
    outcome_definition: str
    historical_logic: str
    counterexamples: list[str]
    future_factor_candidates: list[str]
    evidence: ExperienceEvidence
    tags: list[str]
    updated_at: UtcDatetime


class ExperienceCardDetail(ExperienceCardSummary):
    """经验卡完整详情。"""

    versions: list[ExperienceVersionView]
    maturity_events: list[ExperienceMaturityEvent]
    recent_cases: list[ExperienceCaseView] = Field(default_factory=list)


class ExperienceCardListResponse(_StrictModel):
    """经验卡列表响应。"""

    items: list[ExperienceCardSummary]


class ExperienceCardDraft(_StrictModel):
    """CLI 发布经验卡的输入内容。"""

    experience_id: str | None = None
    title: str
    maturity: Literal["observing"] = "observing"
    applicability: Literal["active", "watch", "inactive"] = "watch"
    horizons: list[ForecastHorizon] = Field(min_length=1)
    scope: list[str] = Field(min_length=1)
    horizon: str
    raw_insight: str
    current_rule: str
    rule: ExperienceRuleV1 | None = None
    trigger_conditions: list[str] = Field(default_factory=list)
    outcome_definition: str
    historical_logic: str
    counterexamples: list[str] = Field(default_factory=list)
    future_factor_candidates: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    change_summary: str
    created_by: str = "codex"


class ExperienceAnalysisResult(_StrictModel):
    """经验规则历史分析结果。"""

    rule: ExperienceRuleV1
    evidence: ExperienceEvidence
    cases: list[ExperienceCaseView]
    baseline_rate_pct: float
    supported: bool
    recommendation: Literal["reject", "observing", "candidate"]
    reasons: list[str]


class PromotionAssessmentView(_StrictModel):
    """经验卡晋升评估响应。"""

    experience_id: str
    current: Literal["observing", "candidate", "validated"]
    recommended: Literal["observing", "candidate", "validated"]
    eligible: bool
    reasons: list[str]
    evidence: ExperienceEvidence


class ForecastScenario(_StrictModel):
    """一个互斥预测情景。"""

    key: str
    label: str
    probability_pct: float = Field(ge=0, le=100)
    direction: ForecastDirection
    summary: str
    expected_path: str


class ForecastIndicator(_StrictModel):
    """预测使用的技术指标。"""

    key: str
    label: str
    display_value: str
    stance: Literal["positive", "negative", "mixed"]
    note: str
    source: str


class ForecastResolutionRule(_StrictModel):
    """预测周期的确定性结算规则。"""

    metric: Literal[
        "end_return_pct",
        "max_return_pct",
        "min_return_pct",
        "max_drawdown_pct",
        "relative_return_pct",
    ]
    operator: ComparisonOperator
    threshold: float
    benchmark_index_code: str | None = None


class ForecastExperienceSnapshot(_StrictModel):
    """预测周期内单张经验卡的使用快照。"""

    experience_id: str
    title: str
    version: int
    maturity: Literal["observing", "candidate", "validated"]
    horizons: list[ForecastHorizon]
    applicable: bool
    triggered: bool
    used_in_prediction: bool
    adjustment_pct: float
    note: str
    trigger_values: dict[str, float | None] = Field(default_factory=dict)
    latest_promotion: ExperienceMaturityEvent | None = None
    promotion_this_run: bool = False


class ForecastHorizonContent(_StrictModel):
    """单个预测周期的完整判断。"""

    key: ForecastHorizon
    label: str
    target_start_date: date
    target_end_date: date
    primary_index_code: str
    benchmark_index_code: str | None = None
    expected_return_low_pct: float | None = None
    expected_return_high_pct: float | None = None
    lookback_label: str
    direction: ForecastDirection
    base_probability_pct: float = Field(ge=0, le=100)
    experience_adjustment_pct: float = Field(ge=-20, le=20)
    direction_probability_pct: float = Field(ge=0, le=100)
    conflict_flag: bool = False
    headline: str
    detail: str
    confirmation: str
    scenarios: list[ForecastScenario] = Field(min_length=1)
    indicators: list[ForecastIndicator]
    experience_snapshots: list[ForecastExperienceSnapshot]
    invalidations: list[str] = Field(min_length=1)
    resolution_rules: list[ForecastResolutionRule] = Field(min_length=1)
    revision_action: RevisionAction
    chain_id: str
    previous_horizon_id: str | None = None

    @model_validator(mode="after")
    def _validate_content(self) -> "ForecastHorizonContent":
        if self.target_end_date < self.target_start_date:
            raise ValueError("预测结束日期不能早于开始日期")
        total = sum(item.probability_pct for item in self.scenarios)
        if abs(total - 100.0) > 0.01:
            raise ValueError("同一周期的情景概率必须合计100%")
        for item in self.experience_snapshots:
            if item.maturity == "observing" and item.used_in_prediction:
                raise ValueError("观察中经验不能参与预测")
            if item.used_in_prediction and not item.triggered:
                raise ValueError("未触发经验不能参与预测")
        return self


class ForecastIndexRange(_StrictModel):
    """指数关键区间。"""

    code: str
    name: str
    support: float
    resistance: float
    expectation: str


class BroadIndexAssessment(_StrictModel):
    """宽基相对偏好。"""

    code: str
    name: str
    rank: int = Field(ge=1)
    preference: Literal["favored", "neutral", "watch"]
    valuation_note: str
    trend_note: str
    attention_condition: str


class ResearchAllocationView(_StrictModel):
    """不可执行的个人研究姿态。"""

    stance: Literal["empty", "light", "balanced", "constructive"]
    stance_label: str
    explanation: str
    preferred_asset: Literal["broad_index", "stock", "balanced"]
    asset_note: str
    risk_note: str


class ForecastRevision(_StrictModel):
    """判断链事件。"""

    revision_id: str
    forecast_id: str
    horizon: ForecastHorizon
    trade_date: date
    target_date: date
    action: RevisionAction
    title: str
    reason: str
    previous_revision_id: str | None
    is_branch_start: bool


class MarketForecastContent(_StrictModel):
    """可发布预测内容。"""

    schema_version: Literal["market_forecast_v1"] = "market_forecast_v1"
    forecast_id: str
    as_of_trade_date: date
    generated_at: UtcDatetime
    data_cutoff: str
    readiness_status: Literal["ready", "partial"]
    daily_report_id: str
    fact_snapshot_hash: str
    feature_snapshot_hash: str
    experience_library_hash: str
    verdict_title: str
    verdict: str
    horizons: list[ForecastHorizonContent] = Field(min_length=4, max_length=4)
    revisions: list[ForecastRevision]
    expected_ranges: list[ForecastIndexRange]
    allocation_view: ResearchAllocationView
    index_assessments: list[BroadIndexAssessment]
    stock_research_boundary: str
    warnings: list[str]

    @model_validator(mode="after")
    def _validate_horizons(self) -> "MarketForecastContent":
        keys = [item.key for item in self.horizons]
        if set(keys) != {"next_day", "next_week", "next_month", "next_year"}:
            raise ValueError("预测必须且只能覆盖日、周、月、年四个周期")
        if len(keys) != len(set(keys)):
            raise ValueError("预测周期不能重复")
        return self


class ForecastOutcomeView(_StrictModel):
    """预测周期结算响应。"""

    horizon_id: str
    horizon_key: ForecastHorizon
    result_status: Literal["pending", "hit", "partial", "miss", "invalidated", "unscorable"]
    actual_return_pct: float | None
    max_return_pct: float | None
    min_return_pct: float | None
    max_drawdown_pct: float | None
    relative_return_pct: float | None
    direction_hit: bool | None
    range_hit: bool | None
    brier_score: float | None
    resolved_at: UtcDatetime


class MarketForecastSummary(_StrictModel):
    """预测列表摘要。"""

    forecast_id: str
    as_of_trade_date: date
    revision_no: int
    status: Literal["published", "superseded"]
    readiness_status: Literal["ready", "partial"]
    verdict_title: str
    generated_at: UtcDatetime
    published_at: UtcDatetime


class MarketForecastDetail(MarketForecastSummary):
    """预测详情。"""

    content: MarketForecastContent
    revisions: list[ForecastRevision]
    outcomes: list[ForecastOutcomeView]


class MarketForecastListResponse(_StrictModel):
    """预测列表响应。"""

    items: list[MarketForecastSummary]


class MarketForecastHistoryItem(_StrictModel):
    """单周期判断链历史项。"""

    horizon_id: str
    forecast_id: str
    as_of_trade_date: date
    target_end_date: date
    direction: ForecastDirection
    direction_probability_pct: float
    revision_action: RevisionAction
    result_status: str
    headline: str


class MarketForecastHistoryResponse(_StrictModel):
    """单周期判断链历史响应。"""

    items: list[MarketForecastHistoryItem]


class ExperienceEvaluation(_StrictModel):
    """预测上下文中的经验当前触发评估。"""

    experience_id: str
    title: str
    version: int
    maturity: Literal["observing", "candidate", "validated"]
    horizon_key: ForecastHorizon
    trigger_state: Literal["triggered", "not_triggered", "unexpressed"]
    trigger_values: dict[str, float | None]
    applicable: bool
    suggested_max_adjustment_pct: float


class MarketForecastContext(_StrictModel):
    """CLI 输出的只读预测上下文。"""

    as_of_trade_date: date
    next_trade_date: date
    target_end_dates: dict[ForecastHorizon, date]
    daily_report_id: str
    daily_report_revision_no: int
    fact_snapshot_hash: str
    readiness_status: Literal["ready", "partial"]
    data_cutoff: str
    feature_snapshot_hash: str
    experience_library_hash: str
    features: dict[str, Any]
    experience_cards: list[ExperienceCardSummary]
    experience_evaluations: list[ExperienceEvaluation]
    prior_horizons: list[dict[str, Any]]
    warnings: list[str]
