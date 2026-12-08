from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel

from quant_etf_api.schemas.types import UtcDatetime


class DailyBar(BaseModel):
    trade_date: date
    code: str
    open_price: float | None = None
    high_price: float | None = None
    low_price: float | None = None
    close_price: float | None = None
    prev_close_price: float | None = None
    change_pct: float | None = None
    volume: float | None = None
    turnover: float | None = None
    source: str = "stub"
    ingested_at: UtcDatetime | None = None


class IndexValuation(BaseModel):
    """指数估值数据（PE/PB 及历史分位）。"""

    trade_date: date
    index_code: str
    pe: float | None = None
    pe_percentile: float | None = None
    pb: float | None = None
    pb_percentile: float | None = None
    dividend_yield: float | None = None
    source: str = "akshare"


class MacroIndicatorSchema(BaseModel):
    """宏观经济指标数据。"""

    indicator_code: str
    indicator_name: str
    period: str
    value: float
    unit: str | None = None
    source: str = "akshare"


class MarketIndicatorPointSchema(BaseModel):
    """日频市场指标的一条观测。"""

    indicator_code: str
    indicator_name: str
    unit: str
    trade_date: date
    value: float


class EtfFlowBucket(BaseModel):
    """宽基 ETF 资金指标的一个分组。"""

    key: str
    label: str


class NationalTeamSeriesPoint(BaseModel):
    """国家队动向逐日观测（金额单位亿元）。

    Attributes:
        flow: 单日净申购。
        cumulative: 自区间首日起的累计净申购。
        mv: 篮子份额市值。
        est_inst: 半年度锚点校准的机构持有市值估算；首个锚点之前为 None。
        benchmark_close: 沪深300 收盘点位。
        bucket_flows: 合计视图下各分组单日净申购；单分组视图为空。
    """

    trade_date: date
    flow: float
    cumulative: float
    mv: float
    est_inst: float | None = None
    benchmark_close: float | None = None
    bucket_flows: dict[str, float] = {}


class NationalTeamAnchor(BaseModel):
    """半年度披露锚点（机构持有市值，亿元）。"""

    period_end: date
    trade_date: date
    inst_mv: float
    mv: float
    inst_ratio: float | None = None


class NationalTeamWave(BaseModel):
    """累计净申购的一个加减仓波段（亿元）。"""

    start_date: date
    end_date: date
    start_value: float
    end_value: float
    change: float
    benchmark_start: float | None = None
    benchmark_end: float | None = None
    bucket_changes: dict[str, float] = {}


class NationalTeamSummary(BaseModel):
    """区间摘要（亿元）。"""

    latest_date: date
    flow_1d: float
    flow_5d: float | None = None
    flow_20d: float | None = None
    cumulative: float
    cumulative_peak: float
    cumulative_peak_date: date
    from_peak: float
    mv_latest: float | None = None
    est_inst_latest: float | None = None
    est_inst_peak: float | None = None
    est_inst_peak_date: date | None = None
    latest_anchor_period: date | None = None
    latest_anchor_inst_mv: float | None = None


class NationalTeamHoldingsResponse(BaseModel):
    """国家队动向（宽基 ETF 资金代理）分析结果。"""

    bucket: str
    bucket_label: str
    buckets: list[EtfFlowBucket]
    series: list[NationalTeamSeriesPoint]
    anchors: list[NationalTeamAnchor]
    waves: list[NationalTeamWave]
    summary: NationalTeamSummary | None = None


class MacroDashboardPoint(BaseModel):
    """宏观看板序列的一个观测。

    宏观指标的 ``ref_date`` 是参考期（月度为当月首日、季度为季末月首日，LPR 为报价日），
    ``available_date`` 是按发布滞后计算的可见日；日频市场指标两者都是 A 股交易日。
    """

    ref_date: date
    available_date: date
    value: float


class MacroDashboardSeries(BaseModel):
    """宏观看板的一条序列。"""

    code: str
    kind: Literal["macro", "market"]
    name: str
    unit: str
    source: str | None = None
    points: list[MacroDashboardPoint]


class BenchmarkIndex(BaseModel):
    """基准指数基本信息。"""

    index_code: str
    index_name: str


class IndexSparkBar(BaseModel):
    """指数列表 K 线小图使用的精简日线（OHLC）。"""

    trade_date: date
    open: float | None = None
    high: float | None = None
    low: float | None = None
    close: float | None = None


class DatasetHealthSummary(BaseModel):
    """单个数据集分区的健康摘要，直接取自 data_health_snapshot（指数、个股共用）。"""

    health_status: str
    earliest_date: date | None = None
    latest_date: date | None = None
    record_count: int = 0
    missing_count: int = 0
    invalid_count: int = 0
    last_checked_at: UtcDatetime | None = None


class IndexSummary(BaseModel):
    """指数列表汇总数据，包含最新行情、估值快照、近期 K 线和日线健康摘要。

    所有行情/估值字段均可为 None，当对应数据表无记录时返回 null，
    前端通过 — 占位符展示；``recent_bars`` 为最近若干交易日日线（升序），
    无数据时为空列表；``bar_health`` 在尚未生成健康快照时为 null。
    不触发数据冷启动拉取，也不重算质量。
    """

    index_code: str
    index_name: str
    close_price: float | None = None
    change_pct: float | None = None
    bar_date: date | None = None
    pe: float | None = None
    pe_percentile: float | None = None
    pb: float | None = None
    pb_percentile: float | None = None
    dividend_yield: float | None = None
    valuation_date: date | None = None
    recent_bars: list[IndexSparkBar] = []
    bar_health: DatasetHealthSummary | None = None


class DateRangeResponse(BaseModel):
    """日线数据日期范围响应。"""

    min_date: date | None = None
    max_date: date | None = None


class IndexCreateRequest(BaseModel):
    """添加基准指数请求。"""

    index_code: str
    name_cn: str | None = None


class IndexCreateResponse(BaseModel):
    """添加基准指数响应。"""

    index: BenchmarkIndex
    message: str


class OverlayLine(BaseModel):
    """K 线叠加中的一条趋势线（价格为对应日期的线值）。"""

    direction: str
    start_date: date
    start_value: float
    end_date: date
    end_value: float
    anchor_dates: list[date]
    touch_dates: list[date]
    break_date: date | None = None
    valid: bool
    broken: bool
    slope_pct_per_day: float
    distance_pct: float
    touch_count: int
    bars_since_touch: int


class OverlayZone(BaseModel):
    """K 线叠加中的一个水平支撑 / 阻挡区域。"""

    center: float
    low: float
    high: float
    touches: int
    origin: str
    first_date: date
    last_touch_date: date
    cross_date: date | None = None
    cross_dir: int = 0
    nearest: str | None = None


class OverlayPivot(BaseModel):
    """已确认摆动点。"""

    trade_date: date
    price: float
    kind: str


class OverlayEvent(BaseModel):
    """目标日仍处于保持窗口内的形态事件。"""

    kind: str
    label: str
    formed_date: date
    confirm_date: date
    level: float
    pivot_dates: list[date]


class TechnicalOverlay(BaseModel):
    """指数 K 线技术结构叠加（截至 as_of 收盘，只用当日及之前数据）。"""

    index_code: str
    as_of: date
    close: float
    window_start: date | None = None
    params: dict[str, float | int]
    up_line: OverlayLine | None = None
    down_line: OverlayLine | None = None
    zones: list[OverlayZone]
    pivots: list[OverlayPivot]
    events: list[OverlayEvent]
    level_outputs: dict[str, float | None]
    pattern_states: dict[str, int]
    notes: list[str]


class OverlayGap(BaseModel):
    """K 线上的一个严格跳空缺口（区间为两根 K 线之间的真空带）。"""

    trade_date: date
    direction: int
    lower: float
    upper: float
    size_pct: float
    fill_date: date | None = None


class IndexGapOverlay(BaseModel):
    """指数在显示区间内形成的严格跳空缺口及其回补日（回补只看截止日及之前的数据）。"""

    index_code: str
    start_date: date
    end_date: date
    min_gap_pct: float
    gaps: list[OverlayGap]


# --- 指数成分对比与行业构成（只读研究视图） ---

ConstituentWeightBasis = Literal["index_weight", "circ_mv", "equal"]


class ConstituentSide(BaseModel):
    """对比一侧的成分集合描述。"""

    kind: Literal["index", "industry"]
    code: str
    name: str
    available: bool
    message: str | None = None
    member_count: int = 0
    weight_basis: ConstituentWeightBasis = "equal"
    # 指数为成分事件起始日，申万行业为所用流通市值的最新交易日
    effective_date: date | None = None
    unweighted_count: int = 0


class ConstituentOverlapStats(BaseModel):
    """两侧成分的集合与权重相似度指标（权重各自归一化到 1）。"""

    intersection_count: int
    left_only_count: int
    right_only_count: int
    union_count: int
    jaccard: float
    left_coverage: float
    right_coverage: float
    left_weight_in_common: float
    right_weight_in_common: float
    weighted_overlap: float


class ConstituentCompareRow(BaseModel):
    """单只成分股在两侧的归属与权重。"""

    stock_code: str
    stock_name: str | None = None
    industry_code: str | None = None
    industry_name: str | None = None
    group: Literal["both", "left_only", "right_only"]
    left_weight: float | None = None
    right_weight: float | None = None


class ConstituentCompareResponse(BaseModel):
    """指数与申万行业或另一指数的成分对比结果。"""

    as_of: date
    left: ConstituentSide
    right: ConstituentSide
    stats: ConstituentOverlapStats | None = None
    rows: list[ConstituentCompareRow]


class IndustryExposureItem(BaseModel):
    """指数在单个申万一级行业上的权重暴露。"""

    industry_code: str | None = None
    industry_name: str
    weight: float
    member_count: int
    industry_member_count: int | None = None
    industry_coverage: float | None = None


class IndustryExposureResponse(BaseModel):
    """指数成分按申万一级行业汇总的构成。"""

    as_of: date
    index: ConstituentSide
    items: list[IndustryExposureItem]
