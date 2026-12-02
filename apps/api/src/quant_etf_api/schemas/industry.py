"""申万行业只读端点 API 模型。"""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field

from quant_etf_api.schemas.types import UtcDatetime


class IndustryIndexSummary(BaseModel):
    """申万一级行业摘要。"""

    industry_code: str
    name_cn: str
    is_benchmark_excluded: bool = False


class IndustryRotationSelection(BaseModel):
    """单日轮动选择结果。"""

    trade_date: str
    selected_codes: list[str] = Field(default_factory=list)
    weights: dict[str, float] = Field(default_factory=dict)


class IndustryRotationResponse(BaseModel):
    """轮动选择结果响应。"""

    selections: list[IndustryRotationSelection]


class IndustrySummaryItem(BaseModel):
    """行业数据管理列表摘要（元数据 + 成分数 + 质量快照 + 最新行情）。"""

    industry_code: str
    name_cn: str
    is_benchmark_excluded: bool = False
    member_count: int = 0
    data_start_date: date | None = None
    data_end_date: date | None = None
    bar_count: int | None = None
    missing_day_count: int | None = None
    quality_checked_at: UtcDatetime | None = None
    latest_trade_date: date | None = None
    latest_close: float | None = None
    latest_change_pct: float | None = None


# 说明：原 `IndustryQualityDetail`（行业详情页质量：industry_universe 快照列 +
# 每请求重算的 OHLC/change_pct 缺失）已随行业质量口径统一而删除。前端改读
# `GET /data-management/datasets/industry_daily_bar?partition_key=<code>`
# 返回的统一健康快照（data_health_snapshot）。
