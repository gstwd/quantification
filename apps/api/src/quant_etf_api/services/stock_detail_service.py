"""个股详情只读查询服务：头部快照、日线（可前复权）、估值与资金流向序列。"""

from __future__ import annotations

from datetime import date
from typing import Literal

from sqlalchemy.orm import Session

from quant_etf_api.domain.stocks.adjust import adjust_qfq
from quant_etf_api.infra.db.models.industry import StockDailyCloseModel
from quant_etf_api.infra.db.models.stock import StockMoneyflowModel
from quant_etf_api.infra.db.repositories.data_health import DataHealthSnapshotRepository
from quant_etf_api.infra.db.repositories.industry import (
    IndustryUniverseRepository,
    StockDailyCloseRepository,
)
from quant_etf_api.infra.db.repositories.stock import StockUniverseRepository
from quant_etf_api.infra.db.repositories.stock_daily import (
    StockDailyBasicRepository,
    StockMoneyflowRepository,
)
from quant_etf_api.schemas.market_data import DailyBar
from quant_etf_api.schemas.stock import (
    StockDatasetHealth,
    StockDetail,
    StockMoneyflowPoint,
    StockValuationPoint,
)
from quant_etf_api.services.ingest_service import to_health_summary

# 详情页展示健康摘要的个股数据集（与数据管理页 dataset_key 一致）
STOCK_DETAIL_DATASETS = ("stock_daily_close", "stock_daily_basic", "stock_moneyflow")

AdjustMode = Literal["qfq", "none"]


class StockNotFoundError(LookupError):
    """股票不在 stock_universe 目录中。"""


def _net(buy: float | None, sell: float | None) -> float | None:
    """计算买卖净额；任一侧缺失时返回 None。"""
    if buy is None or sell is None:
        return None
    return buy - sell


def _bar_to_schema(
    row: StockDailyCloseModel, adjust: AdjustMode, latest_factor: float | None
) -> DailyBar:
    """把个股日线行转换为通用 DailyBar。

    成交量保持手；成交额由千元换算为元，与指数日线口径一致。前复权只调整价格，
    涨跌幅本身不受复权影响。
    """

    def price(value: float | None) -> float | None:
        if adjust == "qfq":
            return adjust_qfq(value, row.adj_factor, latest_factor)
        return value

    return DailyBar(
        trade_date=row.trade_date,
        code=row.stock_code,
        open_price=price(row.open),
        high_price=price(row.high),
        low_price=price(row.low),
        close_price=price(row.close),
        prev_close_price=price(row.pre_close),
        change_pct=row.pct_chg,
        volume=row.vol,
        turnover=row.amount * 1000 if row.amount is not None else None,
        source=row.source,
        ingested_at=row.ingested_at,
    )


def _moneyflow_to_schema(row: StockMoneyflowModel) -> StockMoneyflowPoint:
    """把资金流向行转换为按单子规模拆分的净流入。"""
    return StockMoneyflowPoint(
        trade_date=row.trade_date,
        net_sm_amount=_net(row.buy_sm_amount, row.sell_sm_amount),
        net_md_amount=_net(row.buy_md_amount, row.sell_md_amount),
        net_lg_amount=_net(row.buy_lg_amount, row.sell_lg_amount),
        net_elg_amount=_net(row.buy_elg_amount, row.sell_elg_amount),
        net_mf_amount=row.net_mf_amount,
    )


class StockDetailService:
    """个股详情只读查询。未命中时返回空，不触发任何外部拉取。"""

    def __init__(self, db: Session) -> None:
        """初始化服务。

        Args:
            db: SQLAlchemy 同步 Session。
        """
        self._universe_repo = StockUniverseRepository(db)
        self._industry_repo = IndustryUniverseRepository(db)
        self._close_repo = StockDailyCloseRepository(db)
        self._basic_repo = StockDailyBasicRepository(db)
        self._moneyflow_repo = StockMoneyflowRepository(db)
        self._health_repo = DataHealthSnapshotRepository(db)

    def get_detail(self, stock_code: str) -> StockDetail:
        """读取个股详情头部数据。

        Args:
            stock_code: 个股代码。

        Returns:
            个股详情快照。

        Raises:
            StockNotFoundError: 股票不在目录中。
        """
        row = self._universe_repo.find_by_code(stock_code)
        if row is None:
            raise StockNotFoundError(f"股票 {stock_code} 不在个股目录中")
        industry = (
            self._industry_repo.find_by_code(row.industry_code) if row.industry_code else None
        )
        bars = self._close_repo.find_by_code(stock_code, limit=1)
        basics = self._basic_repo.find_by_code(stock_code, limit=1)
        bar = bars[0] if bars else None
        basic = basics[0] if basics else None
        return StockDetail(
            stock_code=row.stock_code,
            name_cn=row.name_cn,
            ts_code=row.ts_code,
            market=row.market,
            exchange=row.exchange,
            industry_code=row.industry_code,
            industry_name=industry.name_cn if industry else None,
            ipo_date=row.ipo_date,
            delist_date=row.delist_date,
            is_active=row.is_active,
            bar_date=bar.trade_date if bar else None,
            close_price=bar.close if bar else None,
            change_pct=bar.pct_chg if bar else None,
            basic_date=basic.trade_date if basic else None,
            pe_ttm=basic.pe_ttm if basic else None,
            pb=basic.pb if basic else None,
            ps_ttm=basic.ps_ttm if basic else None,
            dv_ttm=basic.dv_ttm if basic else None,
            total_mv=basic.total_mv if basic else None,
            circ_mv=basic.circ_mv if basic else None,
            turnover_rate=basic.turnover_rate if basic else None,
            datasets=[
                StockDatasetHealth(
                    dataset_key=key,
                    health=to_health_summary(self._health_repo.find_one(key, stock_code)),
                )
                for key in STOCK_DETAIL_DATASETS
            ],
        )

    def get_daily_bars(
        self,
        stock_code: str,
        *,
        start: date | None,
        end: date | None,
        limit: int | None,
        adjust: AdjustMode,
    ) -> list[DailyBar]:
        """读取个股日线。

        前复权以该股票最新一个复权因子为基准，与查询区间无关，保证不同区间价格一致。

        Args:
            stock_code: 个股代码。
            start: 起始日期（含）。
            end: 截止日期（含）。
            limit: 只取区间内最近的若干条，None 表示不限。
            adjust: ``qfq`` 前复权，``none`` 不复权。

        Returns:
            日线列表（升序），无数据时为空。
        """
        rows = self._close_repo.find_by_code(stock_code, start, end, limit)
        latest_factor = (
            self._close_repo.latest_adj_factor(stock_code) if adjust == "qfq" and rows else None
        )
        return [_bar_to_schema(row, adjust, latest_factor) for row in rows]

    def get_valuation(
        self, stock_code: str, *, start: date | None, end: date | None, limit: int | None
    ) -> list[StockValuationPoint]:
        """读取个股每日估值与交易指标序列（升序），无数据时为空。"""
        return [
            StockValuationPoint(
                trade_date=row.trade_date,
                pe_ttm=row.pe_ttm,
                pb=row.pb,
                ps_ttm=row.ps_ttm,
                dv_ttm=row.dv_ttm,
                total_mv=row.total_mv,
                circ_mv=row.circ_mv,
                turnover_rate=row.turnover_rate,
            )
            for row in self._basic_repo.find_by_code(stock_code, start, end, limit)
        ]

    def get_moneyflow(
        self, stock_code: str, *, start: date | None, end: date | None, limit: int | None
    ) -> list[StockMoneyflowPoint]:
        """读取个股资金净流入序列（升序），无数据时为空。"""
        return [
            _moneyflow_to_schema(row)
            for row in self._moneyflow_repo.find_by_code(stock_code, start, end, limit)
        ]

    def get_date_range(self, stock_code: str) -> tuple[date | None, date | None]:
        """返回个股日线的最早与最晚交易日。"""
        return self._close_repo.get_date_range(stock_code)
