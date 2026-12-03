"""个股数据页面相关响应模型。"""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel

from quant_etf_api.schemas.market_data import DatasetHealthSummary
from quant_etf_api.schemas.types import UtcDatetime


class StockSummary(BaseModel):
    """个股列表摘要（元数据 + 日线质量快照）。"""

    stock_code: str
    name_cn: str
    industry_code: str | None = None
    industry_name: str | None = None
    ipo_date: date | None = None
    delist_date: date | None = None
    is_active: bool = True
    data_start_date: date | None = None
    data_end_date: date | None = None
    bar_count: int | None = None
    missing_day_count: int | None = None
    quality_checked_at: UtcDatetime | None = None


class StockDatasetHealth(BaseModel):
    """个股详情页单个数据集的健康摘要。"""

    dataset_key: str
    health: DatasetHealthSummary | None = None


class StockDetail(BaseModel):
    """个股详情头部数据：元数据、最新行情、最新每日指标与各数据集健康摘要。

    行情/指标字段在对应表无记录时为 null；只读，不触发补数。
    """

    stock_code: str
    name_cn: str
    ts_code: str | None = None
    market: str | None = None
    exchange: str | None = None
    industry_code: str | None = None
    industry_name: str | None = None
    ipo_date: date | None = None
    delist_date: date | None = None
    is_active: bool = True
    bar_date: date | None = None
    close_price: float | None = None
    change_pct: float | None = None
    basic_date: date | None = None
    pe_ttm: float | None = None
    pb: float | None = None
    ps_ttm: float | None = None
    dv_ttm: float | None = None
    total_mv: float | None = None
    circ_mv: float | None = None
    turnover_rate: float | None = None
    datasets: list[StockDatasetHealth] = []


class StockValuationPoint(BaseModel):
    """个股每日估值与交易指标（Tushare daily_basic 口径：市值单位万元，比率单位 %）。"""

    trade_date: date
    pe_ttm: float | None = None
    pb: float | None = None
    ps_ttm: float | None = None
    dv_ttm: float | None = None
    total_mv: float | None = None
    circ_mv: float | None = None
    turnover_rate: float | None = None


class StockMoneyflowPoint(BaseModel):
    """个股每日资金净流入（买入额 − 卖出额，单位万元）。"""

    trade_date: date
    net_sm_amount: float | None = None
    net_md_amount: float | None = None
    net_lg_amount: float | None = None
    net_elg_amount: float | None = None
    net_mf_amount: float | None = None
