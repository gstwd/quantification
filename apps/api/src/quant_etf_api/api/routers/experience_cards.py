"""个人经验卡只读查询接口。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from quant_etf_api.api.deps import get_db
from quant_etf_api.schemas.market_research import (
    ExperienceCardDetail,
    ExperienceCardListResponse,
)
from quant_etf_api.services.market_experience_service import MarketExperienceService

router = APIRouter(tags=["experience-cards"])


@router.get("/experience-cards", response_model=ExperienceCardListResponse)
def list_experience_cards(
    maturity: str | None = Query(
        default=None,
        pattern="^(observing|candidate|validated)$",
    ),
    horizon: str | None = Query(
        default=None,
        pattern="^(next_day|next_week|next_month|next_year)$",
    ),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> ExperienceCardListResponse:
    """返回个人经验卡列表。"""
    return MarketExperienceService(db).list_cards(
        maturity=maturity,
        horizon=horizon,
        limit=limit,
    )


@router.get("/experience-cards/{experience_id}", response_model=ExperienceCardDetail)
def get_experience_card(
    experience_id: str,
    db: Session = Depends(get_db),
) -> ExperienceCardDetail:
    """返回经验卡详情。"""
    result = MarketExperienceService(db).get_card(experience_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"经验卡 {experience_id} 不存在")
    return result
