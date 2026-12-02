"""申万行业只读端点：行业目录、数据摘要、行业日线与轮动选择预览。"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from quant_etf_api.api.deps import get_db
from quant_etf_api.domain.industry.constants import (
    RRG_LAB_MAX_RANGE_DAYS,
    normalize_sw_code,
)
from quant_etf_api.domain.industry.selection import IndustrySelectionConfig
from quant_etf_api.infra.db.repositories.industry import (
    IndustryDailyBarRepository,
    IndustryUniverseRepository,
)
from quant_etf_api.schemas.industry import (
    IndustryIndexSummary,
    IndustryRotationResponse,
    IndustrySummaryItem,
)
from quant_etf_api.schemas.market_data import DailyBar
from quant_etf_api.services.industry_data_service import IndustryDataService
from quant_etf_api.services.industry_rotation_service import IndustryRotationService

router = APIRouter(prefix="/industry", tags=["industry"])


def _split_codes(raw: str | None) -> list[str] | None:
    """把逗号分隔参数解析为行业代码列表。"""
    if not raw:
        return None
    return [normalize_sw_code(part.strip()) for part in raw.split(",") if part.strip()]


def _validate_range(start: date, end: date) -> None:
    """校验日期区间合法性。"""
    if start > end:
        raise HTTPException(status_code=422, detail="start 不能晚于 end")


def _validate_max_days(start: date, end: date, max_days: int, factor_label: str) -> None:
    """限制调试研究单次查询的自然日跨度，防止响应体与计算窗口失控。"""
    span_days = (end - start).days + 1
    if span_days > max_days:
        raise HTTPException(
            status_code=422,
            detail=(
                f"{factor_label}单次查询最多支持 {max_days} 自然日"
                f"（当前 {span_days} 天），请缩短日期区间后重试"
            ),
        )


@router.get("/indexes", response_model=list[IndustryIndexSummary])
def list_industry_indexes(
    db: Session = Depends(get_db),
) -> list[IndustryIndexSummary]:
    """列出申万一级行业目录。"""
    repo = IndustryUniverseRepository(db)
    return [
        IndustryIndexSummary(
            industry_code=row.industry_code,
            name_cn=row.name_cn,
            is_benchmark_excluded=row.is_benchmark_excluded,
        )
        for row in repo.find_all_active()
    ]


@router.get("/summary", response_model=list[IndustrySummaryItem])
def industry_summary(db: Session = Depends(get_db)) -> list[IndustrySummaryItem]:
    """行业数据管理列表（目录 + 成分数 + 质量快照 + 最新行情）。"""
    return IndustryDataService(db).list_summary()


@router.get("/indexes/{industry_code}/bars", response_model=list[DailyBar])
def industry_daily_bars(
    industry_code: str,
    start_date: date | None = Query(default=None, description="起始日期"),
    end_date: date | None = Query(default=None, description="结束日期"),
    limit: int = Query(
        default=250, ge=1, le=2000, description="未给日期区间时返回最近 N 行；给定区间时不截断"
    ),
    db: Session = Depends(get_db),
) -> list[DailyBar]:
    """查询单个申万一级行业指数日线（K 线数据源）。

    同时给定 start_date 与 end_date 时返回区间内全部日线（不再按 limit 截取最近 N 行，
    否则「近 3 年」等长区间会被静默截成约一年）；否则按 limit 返回最近 N 行。
    """
    code = normalize_sw_code(industry_code)
    if start_date is not None and end_date is not None and start_date > end_date:
        raise HTTPException(status_code=422, detail="start_date 不能晚于 end_date")
    repo = IndustryDailyBarRepository(db)
    if start_date is not None and end_date is not None:
        rows = repo.find_range(start_date, end_date, [code])
    else:
        rows = repo.find_by_code(code)
        rows = rows[-limit:] if limit and len(rows) > limit else rows
    return [
        DailyBar(
            trade_date=row.trade_date,
            code=row.industry_code,
            open_price=row.open_price,
            high_price=row.high_price,
            low_price=row.low_price,
            close_price=row.close_price,
            prev_close_price=row.prev_close_price,
            change_pct=row.change_pct,
            volume=row.volume,
            turnover=row.turnover,
            source=row.source,
            ingested_at=row.ingested_at,
        )
        for row in rows
    ]


@router.get("/rotation", response_model=IndustryRotationResponse)
def get_rotation_selections(
    start: date = Query(..., description="起始日期"),
    end: date = Query(..., description="截止日期"),
    signal: str = Query(default="diffusion_rrg"),
    top_n: int = Query(default=6, ge=1),
    keep_quadrants: str = Query(default="1,2", description="逗号分隔象限"),
    industry_codes: str | None = Query(default=None, description="逗号分隔行业代码"),
    lookback_ratio: int = Query(default=220, ge=1),
    lookback_mom: int = Query(default=60, ge=1),
    smooth_window: int = Query(default=20, ge=1),
    diffusion_lookback: int = Query(default=220, ge=1),
    monthly: bool = Query(default=True, description="True=月末决策，False=逐日决策"),
    db: Session = Depends(get_db),
) -> IndustryRotationResponse:
    """按研报信号规则输出轮动选择（默认月末决策，仅供研究预览）。"""
    _validate_range(start, end)
    _validate_max_days(start, end, RRG_LAB_MAX_RANGE_DAYS, "轮动选择")
    try:
        quadrants = [int(p) for p in keep_quadrants.split(",") if p.strip()]
        rotation = IndustrySelectionConfig(
            signal=signal,
            top_n=top_n,
            keep_quadrants=quadrants,
            lookback_ratio=lookback_ratio,
            lookback_mom=lookback_mom,
            smooth_window=smooth_window,
            diffusion_lookback=diffusion_lookback,
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    try:
        result = IndustryRotationService(db).analyze_selections(
            start=start,
            end=end,
            rotation=rotation,
            industry_codes=_split_codes(industry_codes),
            monthly=monthly,
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    selections = [
        {
            "trade_date": item["trade_date"],
            "selected_codes": item["selected_codes"],
            "weights": item["weights"],
        }
        for item in result["selections"]
    ]
    return IndustryRotationResponse(selections=selections)
