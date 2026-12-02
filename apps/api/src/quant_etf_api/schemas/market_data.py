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


class IndexSummary(BaseModel):
    """指数列表汇总数据，包含最新行情和估值快照。

    所有行情/估值字段均可为 None，当对应数据表无记录时返回 null，
    前端通过 — 占位符展示。不触发数据冷启动拉取。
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
