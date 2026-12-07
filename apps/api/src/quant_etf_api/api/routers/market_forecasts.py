"""个人市场预测只读查询接口。"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from quant_etf_api.api.deps import get_db
from quant_etf_api.schemas.market_research import (
    ForecastPathHistoryResponse,
    ForecastScorecardResponse,
    MarketForecastDetail,
    MarketForecastListResponse,
)
from quant_etf_api.services.market_forecast_service import (
    MarketForecastService,
)

router = APIRouter(tags=["market-forecasts"])


@router.get("/market-forecasts", response_model=MarketForecastListResponse)
def list_market_forecasts(
    limit: int = Query(default=30, ge=1, le=100),
    db: Session = Depends(get_db),
) -> MarketForecastListResponse:
    """返回个人市场预测列表。"""
    return MarketForecastService(db).list_forecasts(limit)


@router.get("/market-forecasts/scorecard", response_model=ForecastScorecardResponse)
def get_market_forecast_scorecard(
    db: Session = Depends(get_db),
) -> ForecastScorecardResponse:
    """返回按结算口径汇总的个人预测成绩单。"""
    return MarketForecastService(db).scorecard()


@router.get(
    "/market-forecasts/{as_of_trade_date}",
    response_model=MarketForecastDetail,
)
def get_market_forecast(
    as_of_trade_date: date,
    revision: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
) -> MarketForecastDetail:
    """返回指定交易日的预测详情。"""
    result = MarketForecastService(db).get_forecast(as_of_trade_date, revision)
    if result is None:
        raise HTTPException(status_code=404, detail=f"{as_of_trade_date} 没有个人预测")
    return result


@router.get(
    "/market-forecasts/{as_of_trade_date}/path-history",
    response_model=ForecastPathHistoryResponse,
)
def get_market_forecast_path_history(
    as_of_trade_date: date,
    limit: int = Query(default=10, ge=1, le=60),
    db: Session = Depends(get_db),
) -> ForecastPathHistoryResponse:
    """返回截至指定日期最近若干版情景路径预测的路径与概率。"""
    return MarketForecastService(db).path_history(as_of_trade_date, limit)
