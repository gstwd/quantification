"""行业数据管理只读端点边界测试。"""

from __future__ import annotations

from datetime import date
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from quant_etf_api.api.routers.industry import industry_daily_bars


def test_bars_inverted_range_returns_422() -> None:
    """K 线端点日期区间颠倒返回 422，不触达仓库。"""
    db = MagicMock()
    with pytest.raises(HTTPException) as exc_info:
        industry_daily_bars(
            "801010",
            start_date=date(2024, 1, 10),
            end_date=date(2024, 1, 2),
            db=db,
        )
    assert exc_info.value.status_code == 422
