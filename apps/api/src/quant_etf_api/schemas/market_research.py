"""个人市场预测与经验卡的严格内容契约。"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from quant_etf_api.domain.research.market_experience import (
    ComparisonOperator,
    OutcomeMetric,
    TriggerLogic,
)
from quant_etf_api.domain.research.market_forecast import (
    PATH_FIRST_POINT_MAX_GAP_PCT,
    PATH_FORECAST_DAYS,
    STYLE_OUTCOMES,
    STYLE_PAIRS,
    ForecastDirection,
    ForecastHorizon,
    RevisionAction,
    StyleOutcome,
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


class StructuredRule(_StrictModel):
    """可确定性判定的条件组，复用经验卡的特征条件。

    用于日报观察项的确认 / 反证条件与预测周期的推翻条件；按交易日逐日判定，
    缺失特征按不满足处理。
    """

    index_code: str = "000300"
    logic: TriggerLogic = "all"
    conditions: list[ExperienceCondition] = Field(min_length=1, max_length=10)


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
    reference_base_rate_pct: float | None = Field(default=None, ge=0, le=100)
    """context 中主指数同方向的历史无条件频率，原样照抄；存量预测为空。"""
    base_rate_deviation_note: str | None = None
    """技术基础概率偏离历史基率超过阈值时的理由。"""
    conflict_flag: bool = False
    headline: str
    detail: str
    confirmation: str
    scenarios: list[ForecastScenario] = Field(min_length=1)
    indicators: list[ForecastIndicator]
    experience_snapshots: list[ForecastExperienceSnapshot]
    invalidations: list[str] = Field(min_length=1)
    invalidation_rules: list[StructuredRule] = Field(default_factory=list)
    """可自动判定的推翻条件；任一条件组在周期内某日成立即判为推翻。"""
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


class ScenarioPathPoint(_StrictModel):
    """情景模拟路径上的一个交易日点位。"""

    trade_date: date
    close: float = Field(gt=0)


class ScenarioKeyLevel(_StrictModel):
    """形态分析中的关键价位。"""

    price: float = Field(gt=0)
    label: str
    kind: Literal["resistance", "support", "neckline", "target"]


class PatternState(_StrictModel):
    """当前 K 线形态的识别状态（主导形态的摘要）。"""

    name: str
    status: Literal["forming", "confirmed", "failed", "none"]
    structure: str
    """结构点描述，例如“左肩 3575 / 头 3455 / 颈线 3700”。"""
    description: str
    primary_pattern_key: str | None = None
    """主导形态在 ``patterns`` 中的键；存量预测没有结构化形态时为空。"""


# 形态级别按形成期 K 线根数划分：短期 ≤20 根（约一个月内），中期 21–120 根，大级别 >120 根
PATTERN_SHORT_MAX_BARS = 20
PATTERN_INTERMEDIATE_MAX_BARS = 120

PatternCategory = Literal["reversal", "continuation", "bilateral"]
PatternTimeframe = Literal["short", "intermediate", "major"]
PatternTrend = Literal["up", "down", "sideways"]


def pattern_timeframe_for_bars(bars: int) -> PatternTimeframe:
    """按形成期 K 线根数返回形态级别。"""
    if bars <= PATTERN_SHORT_MAX_BARS:
        return "short"
    if bars <= PATTERN_INTERMEDIATE_MAX_BARS:
        return "intermediate"
    return "major"


class ChartPattern(_StrictModel):
    """一个结构化识别的价格形态：类别、级别、前置趋势、触发价与测算目标。"""

    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")
    name: str
    """形态名称，例如“头肩底”“上升旗形”“对称三角形”。"""
    category: PatternCategory
    """reversal 反转 / continuation 持续 / bilateral 方向待突破（如对称三角形、矩形）。"""
    timeframe: PatternTimeframe
    """形态级别，必须与 ``start_date`` 至基准日的 K 线根数一致。"""
    prior_trend: PatternTrend
    """形态之前的趋势；反转与持续形态都必须有明确的前置趋势。"""
    bias: ForecastDirection
    """形态完成后指向的方向；方向待突破的形态在确认前写 neutral。"""
    status: Literal["forming", "confirmed", "failed"]
    start_date: date
    """形态形成期的起点（第一个结构点所在交易日）。"""
    structure: str
    """结构点，例如“左肩 3575 / 头 3455 / 右肩 3560 / 颈线 3700”。"""
    trigger_level: float = Field(gt=0)
    """确认价位：颈线、箱体边界或旗形上/下沿。"""
    target_price: float | None = Field(default=None, gt=0)
    """等幅测算目标；方向未定时为空。"""
    volume_check: str
    """量能是否符合该形态的要求，例如“右肩缩量、突破需放量”。"""
    failure_implication: str
    """形态失败后的技术含义，例如“旗形下破转为顶部反转”。"""

    @model_validator(mode="after")
    def _validate_logic(self) -> "ChartPattern":
        if self.category in {"reversal", "continuation"} and self.prior_trend == "sideways":
            raise ValueError(f"形态 {self.key}：反转与持续形态必须有明确的前置趋势")
        trend_direction = {"up": "bullish", "down": "bearish"}.get(self.prior_trend)
        if self.category == "reversal" and self.bias == trend_direction:
            raise ValueError(f"形态 {self.key}：反转形态的方向必须与前置趋势相反")
        if self.category == "reversal" and self.bias == "neutral":
            raise ValueError(f"形态 {self.key}：反转形态必须写明反转后的方向")
        if self.category == "continuation" and self.bias != trend_direction:
            raise ValueError(f"形态 {self.key}：持续形态的方向必须与前置趋势一致")
        if self.category == "bilateral" and self.status == "confirmed" and self.bias == "neutral":
            raise ValueError(f"形态 {self.key}：方向待突破形态确认后必须写明突破方向")
        if self.target_price is not None:
            if self.bias == "neutral":
                raise ValueError(f"形态 {self.key}：方向未定时不能给测算目标")
            if self.bias == "bullish" and self.target_price <= self.trigger_level:
                raise ValueError(f"形态 {self.key}：看涨形态的测算目标必须高于确认价位")
            if self.bias == "bearish" and self.target_price >= self.trigger_level:
                raise ValueError(f"形态 {self.key}：看跌形态的测算目标必须低于确认价位")
        return self


class PathScenario(_StrictModel):
    """带逐日模拟路径的互斥情景。"""

    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")
    """跨日保持稳定的情景键，概率趋势按它连接。"""
    label: str
    probability_pct: float = Field(ge=0, le=100)
    direction: ForecastDirection
    summary: str
    expected_path: str
    """文本锚点，例如“12/10≈3570→12/22 破 3700→1/5≈3800”。"""
    path_points: list[ScenarioPathPoint]
    confirmation: str
    invalidation: str
    pattern_keys: list[str] = Field(default_factory=list)
    """驱动该情景的形态键（引用 ``patterns``），供按形态复盘。"""


class ProbabilityChange(_StrictModel):
    """相对上一版情景路径预测的概率调整及技术理由。"""

    scenario_key: str
    from_pct: float | None = Field(default=None, ge=0, le=100)
    """上一版概率；新增情景为空。"""
    to_pct: float = Field(ge=0, le=100)
    reason: str


class StyleProbabilities(_StrictModel):
    """风格对三分类概率（百分比，合计 100）。"""

    numerator: float = Field(ge=0, le=100)
    """分子（大盘 / 防御一侧）占优。"""
    neutral: float = Field(ge=0, le=100)
    denominator: float = Field(ge=0, le=100)
    """分母（小盘 / 成长一侧）占优。"""

    def as_dict(self) -> dict[str, float]:
        """按类别键返回概率。"""
        return {key: float(getattr(self, key)) for key in STYLE_OUTCOMES}


class StyleKeyLevel(_StrictModel):
    """风格对比值（分子收盘 / 分母收盘）上的关键位。"""

    ratio: float = Field(gt=0)
    label: str
    kind: Literal["resistance", "support"]


class StyleLegView(_StrictModel):
    """风格对中一条腿（指数本身）的纯技术形态判断，口径与上证 ``patterns`` 相同。"""

    index_code: str
    role: Literal["numerator", "denominator"]
    trend: PatternTrend
    """该腿日线所处趋势。"""
    patterns: list[ChartPattern] = Field(default_factory=list)
    """该腿识别到的结构化形态，级别按该腿 K 线根数校验；没有成形结构时为空。"""
    summary: str
    """量价、均线与关键结构的摘要。"""


class StyleView(_StrictModel):
    """一组固定风格对未来 20 个交易日相对强弱的纯技术判断。"""

    pair_key: Literal["size", "risk"]
    numerator_code: str
    denominator_code: str
    last_ratio: float = Field(gt=0)
    """基准日比值（分子收盘 / 分母收盘），等于 context 中该风格对的 ``last_ratio``。"""
    probabilities: StyleProbabilities
    call: StyleOutcome
    """判断类别，必须是概率最高的一类。"""
    call_probability_pct: float = Field(ge=0, le=100)
    reference_base_rate_pct: float | None = Field(default=None, ge=0, le=100)
    """context 中该风格对同类别的历史无条件频率，原样照抄。"""
    base_rate_deviation_note: str | None = None
    technical_analysis: str
    """比值趋势、均线与两条腿各自结构的纯技术分析。"""
    confirmation: str
    invalidation: str
    key_levels: list[StyleKeyLevel] = Field(default_factory=list)
    change_reason: str | None = None
    """相对上一版该轴概率有变化时的技术理由。"""
    ratio_patterns: list[ChartPattern] = Field(default_factory=list)
    """比值本身的结构化形态（比值先于两条腿转向，是最早的切换信号）；价位按比值写。"""
    legs: list[StyleLegView] = Field(default_factory=list)
    """两条腿各自的形态判断；存量预测没有这部分时为空，新发布由服务层要求两条腿齐全。"""

    @model_validator(mode="after")
    def _validate_view(self) -> "StyleView":
        pair = STYLE_PAIRS[self.pair_key]
        if (self.numerator_code, self.denominator_code) != (
            pair.numerator_code,
            pair.denominator_code,
        ):
            raise ValueError(
                f"风格对 {self.pair_key} 必须是 {pair.numerator_code}/{pair.denominator_code}"
            )
        values = self.probabilities.as_dict()
        if abs(sum(values.values()) - 100.0) > 0.01:
            raise ValueError(f"风格对 {self.pair_key} 的概率必须合计100%")
        top = max(values.values())
        if abs(values[self.call] - top) > 0.01:
            raise ValueError(f"风格对 {self.pair_key} 的判断必须是概率最高的一类")
        if abs(self.call_probability_pct - values[self.call]) > 0.01:
            raise ValueError(f"风格对 {self.pair_key} 的判断概率必须等于该类概率")
        expected_legs = {
            pair.numerator_code: "numerator",
            pair.denominator_code: "denominator",
        }
        leg_codes = [leg.index_code for leg in self.legs]
        if len(leg_codes) != len(set(leg_codes)):
            raise ValueError(f"风格对 {self.pair_key} 的腿不能重复")
        for leg in self.legs:
            if expected_legs.get(leg.index_code) != leg.role:
                raise ValueError(
                    f"风格对 {self.pair_key} 的腿 {leg.index_code} 必须是 "
                    f"{pair.numerator_code}（numerator）或 {pair.denominator_code}（denominator）"
                )
            keys = [item.key for item in leg.patterns]
            if len(keys) != len(set(keys)):
                raise ValueError(f"风格对 {self.pair_key} 腿 {leg.index_code} 的形态键不能重复")
        ratio_keys = [item.key for item in self.ratio_patterns]
        if len(ratio_keys) != len(set(ratio_keys)):
            raise ValueError(f"风格对 {self.pair_key} 的比值形态键不能重复")
        return self


class PathExperienceSnapshot(_StrictModel):
    """经验卡在本次预测中的触发快照，只积累数据，不参与概率调整。"""

    experience_id: str
    title: str
    version: int
    maturity: Literal["observing", "candidate", "validated"]
    applicable: bool
    triggered: bool
    trigger_values: dict[str, float | None] = Field(default_factory=dict)
    note: str


class ScenarioPathForecastContent(_StrictModel):
    """未来一个月情景路径预测（纯技术）的可发布内容。"""

    schema_version: Literal["market_forecast_v2"] = "market_forecast_v2"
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
    primary_index_code: str = "000001"
    last_close: float = Field(gt=0)
    path_dates: list[date]
    pattern_state: PatternState
    patterns: list[ChartPattern] = Field(default_factory=list, max_length=6)
    """按级别识别的形态（可同时含中期与短期结构）；存量预测为空列表。"""
    key_levels: list[ScenarioKeyLevel] = Field(min_length=1)
    scenarios: list[PathScenario] = Field(min_length=3, max_length=5)
    base_scenario_key: str
    direction: ForecastDirection
    direction_probability_pct: float = Field(ge=0, le=100)
    reference_base_rate_pct: float | None = Field(default=None, ge=0, le=100)
    """context 中主指数一个月同方向的历史无条件频率，原样照抄。"""
    base_rate_deviation_note: str | None = None
    technical_analysis: str
    """纯技术分析正文：K 线形态、量价、均线与指标。"""
    indicators: list[ForecastIndicator] = Field(min_length=1)
    invalidations: list[str] = Field(min_length=1)
    invalidation_rules: list[StructuredRule] = Field(default_factory=list)
    resolution_rules: list[ForecastResolutionRule] = Field(min_length=1)
    probability_changes: list[ProbabilityChange] = Field(default_factory=list)
    experience_snapshots: list[PathExperienceSnapshot]
    revision_action: RevisionAction
    revision_title: str
    revision_reason: str
    chain_id: str
    previous_horizon_id: str | None = None
    warnings: list[str]
    style_views: list[StyleView] = Field(default_factory=list)
    """规模轴与风险轴判断；发布时两轴必填，存量预测为空列表。"""

    @property
    def target_end_date(self) -> date:
        """路径最后一个交易日。"""
        return self.path_dates[-1]

    @model_validator(mode="after")
    def _validate_paths(self) -> "ScenarioPathForecastContent":
        if len(self.path_dates) != PATH_FORECAST_DAYS:
            raise ValueError(f"情景路径必须覆盖未来 {PATH_FORECAST_DAYS} 个交易日")
        if any(
            later <= earlier for earlier, later in zip(self.path_dates, self.path_dates[1:])
        ):
            raise ValueError("路径日期必须严格递增")
        if self.path_dates[0] <= self.as_of_trade_date:
            raise ValueError("路径日期必须晚于基准日")
        keys = [item.key for item in self.scenarios]
        if len(keys) != len(set(keys)):
            raise ValueError("情景键不能重复")
        if self.base_scenario_key not in keys:
            raise ValueError("基准情景必须是情景之一")
        total = sum(item.probability_pct for item in self.scenarios)
        if abs(total - 100.0) > 0.01:
            raise ValueError("情景概率必须合计100%")
        for scenario in self.scenarios:
            if [item.trade_date for item in scenario.path_points] != self.path_dates:
                raise ValueError(f"情景 {scenario.key} 的路径日期必须与 path_dates 一一对应")
            gap = abs(scenario.path_points[0].close / self.last_close - 1.0) * 100.0
            if gap > PATH_FIRST_POINT_MAX_GAP_PCT:
                raise ValueError(
                    f"情景 {scenario.key} 首日点位偏离基准收盘 {gap:.1f}%，"
                    f"超过 {PATH_FIRST_POINT_MAX_GAP_PCT:.0f}%"
                )
        by_direction: dict[str, float] = {}
        for scenario in self.scenarios:
            by_direction[scenario.direction] = (
                by_direction.get(scenario.direction, 0.0) + scenario.probability_pct
            )
        top = max(by_direction.values())
        if abs(by_direction.get(self.direction, 0.0) - top) > 0.01:
            raise ValueError("预测方向必须是情景概率汇总最高的方向")
        if abs(self.direction_probability_pct - top) > 0.01:
            raise ValueError("方向概率必须等于该方向情景概率之和")
        pattern_keys = [item.key for item in self.patterns]
        if len(pattern_keys) != len(set(pattern_keys)):
            raise ValueError("形态键不能重复")
        for pattern in self.patterns:
            if pattern.start_date > self.as_of_trade_date:
                raise ValueError(f"形态 {pattern.key} 的起点不能晚于基准日")
        primary = self.pattern_state.primary_pattern_key
        if primary is not None and primary not in pattern_keys:
            raise ValueError(f"主导形态 {primary} 不在 patterns 中")
        for scenario in self.scenarios:
            unknown = [key for key in scenario.pattern_keys if key not in pattern_keys]
            if unknown:
                raise ValueError(f"情景 {scenario.key} 引用了不存在的形态 {', '.join(unknown)}")
        change_keys = [item.scenario_key for item in self.probability_changes]
        if len(change_keys) != len(set(change_keys)):
            raise ValueError("同一情景的概率调整只能记录一次")
        current = {item.key: item.probability_pct for item in self.scenarios}
        for change in self.probability_changes:
            if change.scenario_key in current and abs(
                current[change.scenario_key] - change.to_pct
            ) > 0.01:
                raise ValueError(f"情景 {change.scenario_key} 的调整后概率与情景不一致")
        if self.revision_action == "initiated" and self.previous_horizon_id is not None:
            raise ValueError("新判断链不能绑定上一判断")
        style_keys = [item.pair_key for item in self.style_views]
        if len(style_keys) != len(set(style_keys)):
            raise ValueError("同一风格对只能判断一次")
        return self


ForecastContent = Annotated[
    MarketForecastContent | ScenarioPathForecastContent,
    Field(discriminator="schema_version"),
]
"""按 ``schema_version`` 区分的预测内容：v1 四周期存量只读，v2 情景路径为当前版本。"""


class ForecastRuleResultView(_StrictModel):
    """一条结算规则的判定结果；``passed`` 为空表示所需数据缺失。"""

    metric: str
    operator: str
    threshold: float
    benchmark_index_code: str | None = None
    value: float | None = None
    passed: bool | None = None


class ForecastOutcomeView(_StrictModel):
    """预测周期结算响应。

    ``caliber`` 为 ``forecast_resolution_v1`` 的存量结算只有方向、区间与方向 Brier，
    v2 字段为空。
    """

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
    caliber: str = "forecast_resolution_v1"
    realized_direction: ForecastDirection | None = None
    rules_hit: Literal["all", "partial", "none"] | None = None
    rule_results: list[ForecastRuleResultView] = Field(default_factory=list)
    base_brier_score: float | None = None
    multiclass_brier_score: float | None = None
    climatology_brier_score: float | None = None
    path_scores: dict[str, Any] | None = None
    """情景路径误差（``scenario_path_v1``）：各情景 MAPE、最接近情景及其概率。"""
    style_scores: list[dict[str, Any]] | None = None
    """风格对结算（``style_pair_v1``）：比值变化、实际类别、命中与 Brier；没有风格判断时为空。"""


class ForecastWaitingItem(_StrictModel):
    """已到期但行情未覆盖完整的周期，暂不结算。"""

    horizon_id: str
    horizon_key: ForecastHorizon
    target_end_date: date
    missing_dates: list[date]


class ForecastResolveResponse(_StrictModel):
    """一次结算的结果：已结算周期与等待数据的周期。"""

    resolved: list[ForecastOutcomeView]
    waiting: list[ForecastWaitingItem]


class ForecastCalibrationBucket(_StrictModel):
    """校准分档：该档预测概率均值与实际方向命中率。"""

    low_pct: float
    high_pct: float
    count: int
    mean_probability_pct: float
    hit_rate_pct: float


class ForecastScorecardRow(_StrictModel):
    """单个周期 × 结算口径的成绩汇总。"""

    horizon_key: ForecastHorizon
    caliber: str
    resolved: int
    scored: int
    unscorable: int
    invalidated: int
    direction_hit_rate_pct: float | None
    rules_all_hit_rate_pct: float | None
    mean_brier: float | None
    mean_base_brier: float | None
    mean_multiclass_brier: float | None
    mean_climatology_brier: float | None
    experience_gain: float | None
    calibration: list[ForecastCalibrationBucket]


class StyleScorecardRow(_StrictModel):
    """单个风格对的判断成绩，另按两轴一致 / 背离分组统计命中率。"""

    pair_key: str
    label: str
    resolved: int
    scored: int
    hit_rate_pct: float | None
    mean_brier: float | None
    mean_multiclass_brier: float | None
    mean_climatology_brier: float | None
    aligned_scored: int
    aligned_hit_rate_pct: float | None
    diverged_scored: int
    diverged_hit_rate_pct: float | None


class ForecastScorecardResponse(_StrictModel):
    """个人预测成绩单。"""

    rows: list[ForecastScorecardRow]
    neutral_band_pct: dict[ForecastHorizon, float]
    current_caliber: str
    style_rows: list[StyleScorecardRow] = Field(default_factory=list)
    """风格对判断成绩（口径 ``style_pair_v1``）。"""
    style_neutral_band_pct: dict[str, float] = Field(default_factory=dict)
    """各风格对 20 日比值变化的中性带。"""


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


class ForecastInvalidationView(_StrictModel):
    """结构化推翻条件的触发记录。"""

    horizon_key: ForecastHorizon
    invalidated_on: date
    rule_index: int
    values: dict[str, float | None]


class MarketForecastDetail(MarketForecastSummary):
    """预测详情。"""

    content: ForecastContent
    revisions: list[ForecastRevision]
    outcomes: list[ForecastOutcomeView]
    invalidations: list[ForecastInvalidationView] = Field(default_factory=list)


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


class ForecastPathHistoryScenario(_StrictModel):
    """历史情景路径预测中的单个情景。"""

    key: str
    label: str
    probability_pct: float
    direction: ForecastDirection
    path_points: list[ScenarioPathPoint]


class ForecastPathHistoryItem(_StrictModel):
    """一版情景路径预测的路径与概率。"""

    forecast_id: str
    as_of_trade_date: date
    last_close: float
    base_scenario_key: str
    scenarios: list[ForecastPathHistoryScenario]


class ForecastPathHistoryResponse(_StrictModel):
    """截至指定日期的最近若干版情景路径预测，按基准日升序。"""

    primary_index_code: str | None
    items: list[ForecastPathHistoryItem]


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


class BaseRateCellView(_StrictModel):
    """一组历史样本在给定周期后的方向频率（%），区间按有效样本计算。"""

    dimension: str
    bucket: str
    samples: int
    effective_samples: float
    rates_pct: dict[ForecastDirection, float]
    wilson_low_pct: dict[ForecastDirection, float]
    wilson_high_pct: dict[ForecastDirection, float]


class HorizonBaseRates(_StrictModel):
    """单指数单周期的历史基率：无条件频率与当前状态所在桶的条件频率。"""

    index_code: str
    horizon_key: ForecastHorizon
    neutral_band_pct: float
    sample_start: date
    sample_end: date
    unconditional: BaseRateCellView
    conditional: list[BaseRateCellView]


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
    base_rates: list[HorizonBaseRates] = Field(default_factory=list)
    feature_catalog: list[ExperienceFeatureRef] = Field(default_factory=list)
    """可在 ``invalidation_rules`` 中引用的标准特征；正式因子模板也可按 source=factor 引用。"""
    primary_index_code: str = "000001"
    """情景路径预测的主指数。"""
    path_dates: list[date] = Field(default_factory=list)
    """未来 20 个交易日，情景路径点位必须与之一一对应。"""
    recent_bars: list[dict[str, Any]] = Field(default_factory=list)
    """主指数最近 120 根日线（含 MA5/10/20/60），供形态识别与级别校验。"""
    recent_weekly_bars: list[dict[str, Any]] = Field(default_factory=list)
    """主指数最近 60 根周线（含周 MA10/20/40），供判断形态前置趋势与大级别背景。"""
    technical_structure: dict[str, Any] | None = None
    """主指数确定性技术结构：趋势线、支撑阻力区、摆动点、形态事件、跳空缺口与 TD 序列。"""
    prior_path_forecast: dict[str, Any] | None = None
    """上一版情景路径预测（周期 ID、判断链、情景概率与路径）；没有时为空。"""
    style_pairs: list[dict[str, Any]] = Field(default_factory=list)
    """固定风格对的比值序列与技术结构、两条腿的日线 / 周线 / 技术结构、阶段变化、历史基率与
    上一版判断，供写 ``style_views``。"""
