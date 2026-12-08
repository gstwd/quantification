from __future__ import annotations

from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from quant_etf_api.api.deps import get_db
from quant_etf_api.domain.market_data.indicators import MARKET_INDICATORS
from quant_etf_api.domain.technical.overlay import OverlayParams
from quant_etf_api.infra.db.repositories.market_indicator import MarketIndicatorRepository
from quant_etf_api.infra.time import today_cn
from quant_etf_api.infra.trading_calendar import TradingCalendar
from quant_etf_api.schemas.market_data import (
    BenchmarkIndex,
    ConstituentCompareResponse,
    DailyBar,
    DateRangeResponse,
    IndexGapOverlay,
    IndexSummary,
    IndustryExposureResponse,
    IndexValuation,
    MacroDashboardSeries,
    MacroIndicatorSchema,
    MarketIndicatorPointSchema,
    NationalTeamHoldingsResponse,
    TechnicalOverlay,
)
from quant_etf_api.schemas.pagination import PaginatedResponse
from quant_etf_api.schemas.stock import (
    StockDetail,
    StockMoneyflowPoint,
    StockSummary,
    StockValuationPoint,
)
from quant_etf_api.services.constituent_compare_service import (
    ConstituentCompareService,
    ConstituentTargetNotFound,
)
from quant_etf_api.services.index_service import IndexService
from quant_etf_api.services.national_team_service import (
    DEFAULT_WAVE_THRESHOLD,
    NationalTeamService,
)
from quant_etf_api.services.ingest_service import IngestService
from quant_etf_api.services.macro_dashboard_service import (
    MacroDashboardService,
    UnknownIndicatorError,
)
from quant_etf_api.services.stock_data_service import StockDataService
from quant_etf_api.services.stock_detail_service import StockDetailService, StockNotFoundError
from quant_etf_api.services.technical_overlay_service import (
    TechnicalOverlayError,
    TechnicalOverlayNotFound,
    TechnicalOverlayService,
)

router = APIRouter(tags=["market-data"])


@router.get("/market-data/previous-trading-day")
def get_previous_trading_day() -> dict[str, str]:
    """获取前一交易日，供指数详情页判断数据新鲜度。"""
    yesterday = today_cn() - timedelta(days=1)
    previous = TradingCalendar().latest_trading_day(yesterday)
    return {"trade_date": previous.isoformat()}


@router.get("/market-data/indexes", response_model=list[BenchmarkIndex])
def list_benchmark_indexes(
    db: Session = Depends(get_db),
) -> list[BenchmarkIndex]:
    """列出所有活跃的基准指数。"""
    return IndexService(db).list_indexes()


@router.get("/market-data/indexes/summary", response_model=list[IndexSummary])
def list_index_summaries(
    db: Session = Depends(get_db),
) -> list[IndexSummary]:
    """列出所有活跃指数的汇总数据（最新行情 + 估值快照）。

    不触发数据冷启动拉取 —— 若某指数暂无行情或估值数据，对应字段返回 null。
    前端指数列表页只需一次请求即可获取全部所需数据。
    """
    return IngestService(db).get_index_summaries()


@router.get("/market-data/stocks", response_model=PaginatedResponse[StockSummary])
def list_stock_summaries(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=200),
    keyword: str | None = Query(default=None, description="股票代码/名称关键字"),
    industry_code: str | None = Query(default=None, description="申万一级行业代码"),
    status: str | None = Query(default=None, description="active=活跃, delisted=已退市"),
    db: Session = Depends(get_db),
) -> PaginatedResponse[StockSummary]:
    """分页查询个股元数据与日线质量快照（个股数据列表页）。"""
    items, total = StockDataService(db).list_stocks(
        offset=offset,
        limit=limit,
        keyword=keyword,
        industry_code=industry_code,
        status=status,
    )
    return PaginatedResponse(items=items, total=total, offset=offset, limit=limit)


def _resolve_window(
    start_date: date | None, end_date: date | None, limit: int
) -> tuple[date | None, date | None, int | None]:
    """校验个股序列查询区间：同时给出起止日期时返回整段区间，否则取最近 limit 条。

    Raises:
        HTTPException: 起始日期晚于截止日期时返回 422。
    """
    if start_date and end_date:
        if start_date > end_date:
            raise HTTPException(status_code=422, detail="start_date 不能晚于 end_date")
        return start_date, end_date, None
    return start_date, end_date, limit


@router.get("/market-data/stocks/{stock_code}", response_model=StockDetail)
def stock_detail(
    stock_code: str,
    db: Session = Depends(get_db),
) -> StockDetail:
    """个股详情头部：元数据、最新行情与每日指标、各数据集健康摘要（只读）。"""
    try:
        return StockDetailService(db).get_detail(stock_code)
    except StockNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/market-data/stocks/{stock_code}/daily-bars", response_model=list[DailyBar])
def stock_daily_bars(
    stock_code: str,
    start_date: date | None = Query(default=None, description="起始日期"),
    end_date: date | None = Query(default=None, description="结束日期"),
    limit: int = Query(default=250, ge=1, le=2000),
    adjust: Literal["qfq", "none"] = Query(default="qfq", description="qfq=前复权, none=不复权"),
    db: Session = Depends(get_db),
) -> list[DailyBar]:
    """个股日线（只读；成交量单位手、成交额单位元）。"""
    start, end, max_rows = _resolve_window(start_date, end_date, limit)
    return StockDetailService(db).get_daily_bars(
        stock_code, start=start, end=end, limit=max_rows, adjust=adjust
    )


@router.get("/market-data/stocks/{stock_code}/valuation", response_model=list[StockValuationPoint])
def stock_valuation(
    stock_code: str,
    start_date: date | None = Query(default=None, description="起始日期"),
    end_date: date | None = Query(default=None, description="结束日期"),
    limit: int = Query(default=250, ge=1, le=2000),
    db: Session = Depends(get_db),
) -> list[StockValuationPoint]:
    """个股每日估值与交易指标序列（只读）。"""
    start, end, max_rows = _resolve_window(start_date, end_date, limit)
    return StockDetailService(db).get_valuation(stock_code, start=start, end=end, limit=max_rows)


@router.get("/market-data/stocks/{stock_code}/moneyflow", response_model=list[StockMoneyflowPoint])
def stock_moneyflow(
    stock_code: str,
    start_date: date | None = Query(default=None, description="起始日期"),
    end_date: date | None = Query(default=None, description="结束日期"),
    limit: int = Query(default=250, ge=1, le=2000),
    db: Session = Depends(get_db),
) -> list[StockMoneyflowPoint]:
    """个股资金净流入序列（只读）。"""
    start, end, max_rows = _resolve_window(start_date, end_date, limit)
    return StockDetailService(db).get_moneyflow(stock_code, start=start, end=end, limit=max_rows)


@router.get("/market-data/stocks/{stock_code}/date-range", response_model=DateRangeResponse)
def stock_date_range(
    stock_code: str,
    db: Session = Depends(get_db),
) -> DateRangeResponse:
    """返回个股日线数据的日期范围。"""
    min_d, max_d = StockDetailService(db).get_date_range(stock_code)
    return DateRangeResponse(min_date=min_d, max_date=max_d)


@router.get("/market-data/indexes/{index_code}/daily-bars", response_model=list[DailyBar])
def index_daily_bars(
    index_code: str,
    start_date: date | None = Query(default=None, description="起始日期"),
    end_date: date | None = Query(default=None, description="结束日期"),
    limit: int = Query(default=30, ge=1, le=2000),
    db: Session = Depends(get_db),
) -> list[DailyBar]:
    """指数日线行情（读穿透缓存，冷启动时从 AkShare 拉取）。"""
    return IngestService(db).get_index_daily_bars(
        index_code, limit, start_date=start_date, end_date=end_date
    )


@router.get("/market-data/indexes/{index_code}/technical-overlay", response_model=TechnicalOverlay)
def index_technical_overlay(
    index_code: str,
    end_date: date | None = Query(default=None, description="截止日（缺省为最新日线）"),
    trend_window: int = Query(default=120, ge=40, le=400, description="趋势线窗口（交易日）"),
    level_window: int = Query(default=250, ge=60, le=400, description="水平区域窗口（交易日）"),
    swing_span: int = Query(default=5, ge=2, le=20, description="摆动点左右跨度"),
    trend_tolerance_pct: float = Query(default=1.0, ge=0.2, le=5.0, description="触线容差%"),
    level_tolerance_pct: float = Query(default=1.5, ge=0.2, le=5.0, description="区域容差%"),
    break_pct: float = Query(default=2.0, ge=0.5, le=10.0, description="破位 / 穿越幅度%"),
    min_touches: int = Query(default=3, ge=2, le=6, description="趋势线有效触点数"),
    event_window: int = Query(default=10, ge=1, le=60, description="形态事件保持日数"),
    db: Session = Depends(get_db),
) -> TechnicalOverlay:
    """指数 K 线技术结构叠加：趋势线、水平区域、摆动点与形态事件（只读现算）。"""
    params = OverlayParams(
        trend_window=trend_window,
        level_window=level_window,
        span=swing_span,
        trend_tolerance_pct=trend_tolerance_pct,
        level_tolerance_pct=level_tolerance_pct,
        break_pct=break_pct,
        min_touches=min_touches,
        event_window=event_window,
    )
    try:
        return TechnicalOverlayService(db).overlay(index_code, end_date, params)
    except TechnicalOverlayNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except TechnicalOverlayError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/market-data/indexes/{index_code}/gap-overlay", response_model=IndexGapOverlay)
def index_gap_overlay(
    index_code: str,
    start_date: date = Query(description="区间起始日（含）"),
    end_date: date | None = Query(default=None, description="截止日（缺省为最新日线）"),
    min_gap_pct: float = Query(default=0.0, ge=0.0, le=5.0, description="缺口幅度下限%"),
    db: Session = Depends(get_db),
) -> IndexGapOverlay:
    """指数 K 线跳空缺口叠加：区间内形成的严格缺口与回补日（只读现算）。"""
    try:
        return TechnicalOverlayService(db).gaps(index_code, start_date, end_date, min_gap_pct)
    except TechnicalOverlayNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except TechnicalOverlayError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get(
    "/market-data/indexes/{index_code}/constituent-compare",
    response_model=ConstituentCompareResponse,
)
def index_constituent_compare(
    index_code: str,
    target_type: Literal["industry", "index"] = Query(description="对比对象类型"),
    target_code: str = Query(min_length=1, description="申万一级行业或系统指数代码"),
    as_of: date | None = Query(default=None, description="对比日期（缺省为今天）"),
    db: Session = Depends(get_db),
) -> ConstituentCompareResponse:
    """指数与申万行业或另一指数的成分对比：交集、Jaccard、覆盖率与权重重叠（只读）。"""
    try:
        return ConstituentCompareService(db).compare(
            index_code, target_type, target_code, as_of or today_cn()
        )
    except ConstituentTargetNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get(
    "/market-data/indexes/{index_code}/industry-exposure",
    response_model=IndustryExposureResponse,
)
def index_industry_exposure(
    index_code: str,
    as_of: date | None = Query(default=None, description="统计日期（缺省为今天）"),
    db: Session = Depends(get_db),
) -> IndustryExposureResponse:
    """指数成分按申万一级行业汇总的权重构成（只读）。"""
    try:
        return ConstituentCompareService(db).industry_exposure(index_code, as_of or today_cn())
    except ConstituentTargetNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/market-data/indexes/{index_code}/valuation", response_model=list[IndexValuation])
def index_valuation(
    index_code: str,
    start_date: date | None = Query(default=None, description="起始日期"),
    end_date: date | None = Query(default=None, description="结束日期"),
    limit: int = Query(default=30, ge=1, le=2000),
    db: Session = Depends(get_db),
) -> list[IndexValuation]:
    """指数 PE/PB 估值历史（读穿透缓存，冷启动时从 AkShare 拉取）。"""
    return IngestService(db).get_index_valuation(
        index_code, limit, start_date=start_date, end_date=end_date
    )


@router.get("/market-data/macro/{indicator_code}", response_model=list[MacroIndicatorSchema])
def macro_indicators(
    indicator_code: str,
    limit: int = Query(default=60, ge=1, le=600),
    db: Session = Depends(get_db),
) -> list[MacroIndicatorSchema]:
    """宏观指标数据（读穿透缓存，冷启动时从 AkShare 拉取）。

    indicator_code 见 ``domain.market_data.indicators.MACRO_INDICATORS``。
    """
    return IngestService(db).get_macro_indicators(indicator_code, limit)


@router.get("/market-data/macro-dashboard", response_model=list[MacroDashboardSeries])
def macro_dashboard(
    codes: str = Query(..., min_length=1, description="逗号分隔的宏观 / 日频市场指标代码"),
    start: date = Query(..., description="起始日（宏观指标按参考期过滤）"),
    db: Session = Depends(get_db),
) -> list[MacroDashboardSeries]:
    """宏观看板：一次读取多条指标序列（只读，未同步时返回空序列，不触发拉取）。"""
    try:
        return MacroDashboardService(db).series(codes.split(","), start)
    except UnknownIndicatorError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get(
    "/market-data/market-indicators/{indicator_code}",
    response_model=list[MarketIndicatorPointSchema],
)
def market_indicator_series(
    indicator_code: str,
    limit: int = Query(default=250, ge=1, le=5000),
    db: Session = Depends(get_db),
) -> list[MarketIndicatorPointSchema]:
    """日频市场指标最近 N 条（只读，未同步时返回空列表，不触发拉取）。

    indicator_code 见 ``domain.market_data.indicators.MARKET_INDICATORS``。
    """
    meta = MARKET_INDICATORS.get(indicator_code)
    if meta is None:
        raise HTTPException(status_code=404, detail=f"未知的市场指标 {indicator_code}")
    name, unit, _group = meta
    return [
        MarketIndicatorPointSchema(
            indicator_code=indicator_code,
            indicator_name=name,
            unit=unit,
            trade_date=trade_date,
            value=value,
        )
        for trade_date, value in MarketIndicatorRepository(db).find_latest(indicator_code, limit)
    ]


@router.get(
    "/market-data/national-team/holdings",
    response_model=NationalTeamHoldingsResponse,
)
def national_team_holdings(
    start: date | None = Query(default=None, description="区间起点（含），缺省为数据起点"),
    end: date | None = Query(default=None, description="区间终点（含），缺省为最新数据"),
    bucket: str = Query(default="total", description="分组：total / hs300 / sz50 / ..."),
    threshold: float = Query(
        default=DEFAULT_WAVE_THRESHOLD, gt=0, description="波段摆动阈值（亿元）"
    ),
    db: Session = Depends(get_db),
) -> NationalTeamHoldingsResponse:
    """国家队动向（宽基 ETF 资金代理）：累计净申购、加减仓波段与机构持有量估算。

    只读：数据未同步时返回空序列，不触发拉取。
    """
    try:
        result = NationalTeamService(db).holdings(
            start=start, end=end, bucket=bucket, threshold=threshold
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return NationalTeamHoldingsResponse(**result)


# --- 日期范围元数据端点 ---


@router.get("/market-data/indexes/{index_code}/date-range", response_model=DateRangeResponse)
def index_date_range(
    index_code: str,
    db: Session = Depends(get_db),
) -> DateRangeResponse:
    """返回指定指数日线数据的日期范围。"""
    min_d, max_d = IngestService(db).get_index_date_range(index_code)
    return DateRangeResponse(min_date=min_d, max_date=max_d)


# 说明：指数数据质量不再在此暴露独立口径。日线/估值/缺口/异常的统一口径
# 取自 data_health_snapshot，通过 `GET /data-management/datasets/{dataset_key}`
# 按 partition_key=<index_code> 查询（数据管理页同源）。
