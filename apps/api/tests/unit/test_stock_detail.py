"""个股详情只读查询的单元测试。

覆盖单股区间/limit 查询、前复权以最新复权因子为基准、成交额单位换算、
资金净流入拆分、股票不存在时 404，以及日期区间颠倒时 422。
"""

from __future__ import annotations

from datetime import date, timedelta
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from quant_etf_api.api.routers.market_data import stock_daily_bars, stock_detail
from quant_etf_api.infra.db.models.core import DataHealthSnapshotModel
from quant_etf_api.infra.db.models.industry import IndustryUniverseModel, StockDailyCloseModel
from quant_etf_api.infra.db.models.stock import (
    StockDailyBasicModel,
    StockMoneyflowModel,
    StockUniverseModel,
)
from quant_etf_api.infra.db.repositories.industry import StockDailyCloseRepository
from quant_etf_api.services.stock_detail_service import StockDetailService, StockNotFoundError

_CODE = "600000"
_START = date(2026, 1, 1)


def _engine() -> Engine:
    """创建个股详情所需表的内存库（健康快照表含 JSONB，由测试替换仓库）。"""
    engine = create_engine("sqlite://")
    for model in (
        StockUniverseModel,
        IndustryUniverseModel,
        StockDailyCloseModel,
        StockDailyBasicModel,
        StockMoneyflowModel,
    ):
        model.__table__.create(engine)
    return engine


def _seed(session: Session) -> None:
    """写入 1 只股票 10 个交易日：前 5 天复权因子 1.0，后 5 天 2.0（模拟除权）。"""
    session.add(StockUniverseModel(stock_code=_CODE, name_cn="测试银行", industry_code="801780"))
    session.add(IndustryUniverseModel(industry_code="801780", name_cn="银行"))
    for i in range(10):
        day = _START + timedelta(days=i)
        session.add(
            StockDailyCloseModel(
                id=i + 1,
                trade_date=day,
                stock_code=_CODE,
                open=10.0,
                high=11.0,
                low=9.0,
                close=10.0,
                pre_close=10.0,
                pct_chg=0.5,
                vol=1000.0,
                amount=50.0,
                adj_factor=1.0 if i < 5 else 2.0,
                source="tushare",
            )
        )
        session.add(
            StockDailyBasicModel(id=i + 1, trade_date=day, stock_code=_CODE, pe_ttm=5.0 + i, pb=0.6)
        )
        session.add(
            StockMoneyflowModel(
                id=i + 1,
                trade_date=day,
                stock_code=_CODE,
                buy_lg_amount=300.0,
                sell_lg_amount=100.0,
                buy_sm_amount=50.0,
                sell_sm_amount=None,
                net_mf_amount=120.0,
            )
        )
    session.commit()


def _snapshot(dataset_key: str, partition_key: str) -> DataHealthSnapshotModel | None:
    """模拟健康快照仓库：只有日线数据集有快照。"""
    if dataset_key != "stock_daily_close" or partition_key != _CODE:
        return None
    return DataHealthSnapshotModel(
        dataset_key=dataset_key,
        partition_key=partition_key,
        health_status="healthy",
        earliest_date=_START,
        latest_date=_START + timedelta(days=9),
        record_count=10,
        missing_count=0,
        invalid_count=0,
    )


def test_find_by_code_range_and_limit() -> None:
    """单股查询按升序返回；limit 取区间内最近 N 条。"""
    with Session(_engine()) as session:
        _seed(session)
        repo = StockDailyCloseRepository(session)
        recent = repo.find_by_code(_CODE, limit=3)
        ranged = repo.find_by_code(_CODE, _START, _START + timedelta(days=3))

        assert [r.trade_date for r in recent] == [_START + timedelta(days=d) for d in (7, 8, 9)]
        assert len(ranged) == 4
        assert ranged[0].trade_date == _START
        assert repo.get_date_range(_CODE) == (_START, _START + timedelta(days=9))
        assert repo.find_by_code("000001") == []


def test_daily_bars_qfq_uses_latest_factor_and_converts_amount() -> None:
    """前复权以全序列最新因子为基准，与查询区间无关；成交额由千元换算为元。"""
    with Session(_engine()) as session:
        _seed(session)
        service = StockDetailService(session)
        early = service.get_daily_bars(
            _CODE, start=_START, end=_START + timedelta(days=1), limit=None, adjust="qfq"
        )
        raw = service.get_daily_bars(_CODE, start=None, end=None, limit=2, adjust="none")

        assert early[0].close_price == pytest.approx(5.0)
        assert early[0].turnover == pytest.approx(50_000.0)
        assert early[0].volume == pytest.approx(1000.0)
        assert [b.close_price for b in raw] == [10.0, 10.0]


def test_detail_and_series_mapping() -> None:
    """详情头部取最新行情/指标与健康摘要；资金净额缺一侧时为 None。"""
    with Session(_engine()) as session:
        _seed(session)
        service = StockDetailService(session)
        service._health_repo = MagicMock(find_one=MagicMock(side_effect=_snapshot))
        detail = service.get_detail(_CODE)
        flows = service.get_moneyflow(_CODE, start=None, end=None, limit=1)
        valuation = service.get_valuation(_CODE, start=None, end=None, limit=None)

        assert detail.industry_name == "银行"
        assert detail.bar_date == _START + timedelta(days=9)
        assert detail.pe_ttm == pytest.approx(14.0)
        health = {d.dataset_key: d.health for d in detail.datasets}
        assert health["stock_daily_close"] is not None
        assert health["stock_daily_close"].record_count == 10
        assert health["stock_moneyflow"] is None
        assert flows[0].net_lg_amount == pytest.approx(200.0)
        assert flows[0].net_sm_amount is None
        assert len(valuation) == 10

        with pytest.raises(StockNotFoundError):
            service.get_detail("000001")


def test_detail_unknown_stock_returns_404() -> None:
    """股票不在目录中时详情端点返回 404。"""
    with Session(_engine()) as session:
        with pytest.raises(HTTPException) as exc_info:
            stock_detail("000001", db=session)
    assert exc_info.value.status_code == 404


def test_bars_inverted_range_returns_422() -> None:
    """日线端点日期区间颠倒返回 422，不触达仓库。"""
    db = MagicMock()
    with pytest.raises(HTTPException) as exc_info:
        stock_daily_bars(
            _CODE,
            start_date=date(2026, 1, 10),
            end_date=date(2026, 1, 2),
            limit=250,
            adjust="qfq",
            db=db,
        )
    assert exc_info.value.status_code == 422
    db.query.assert_not_called()
