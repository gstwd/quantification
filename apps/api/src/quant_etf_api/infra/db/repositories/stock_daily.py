"""Tushare 个股每日指标与资金流向仓库。"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from quant_etf_api.infra.db.models.stock import (
    StockDailyBasicModel,
    StockMoneyflowModel,
)
from quant_etf_api.infra.db.repositories.base import BaseRepository

_PG_INSERT_CHUNK_SIZE = 500
# 字段投影查询每批个股数：按日期区间扫描一次即可覆盖全市场个股，分块会重复扫描区间
_FIELD_QUERY_CODE_CHUNK = 6000


class _StockDailyRepository(BaseRepository):
    """个股日频明细仓库公共实现（每日指标 / 资金流向）。"""

    _model: type[Any]
    _constraint: str
    _update_columns: set[str]

    def latest_date(self) -> date | None:
        """查询当前表最新交易日期。"""
        return self._db.query(func.max(self._model.trade_date)).scalar()

    def count_trade_date(self, trade_date: date) -> int:
        """统计指定交易日已写入的行数。"""
        return int(
            self._db.query(func.count()).filter(self._model.trade_date == trade_date).scalar() or 0
        )

    def trading_dates(self, start: date, end: date) -> list[date]:
        """查询区间内已写入的交易日（去重升序）。"""
        rows = (
            self._db.query(self._model.trade_date)
            .filter(
                self._model.trade_date >= start,
                self._model.trade_date <= end,
            )
            .distinct()
            .order_by(self._model.trade_date.asc())
            .all()
        )
        return [r[0] for r in rows]

    def find_by_code(
        self,
        stock_code: str,
        start: date | None = None,
        end: date | None = None,
        limit: int | None = None,
    ) -> list[Any]:
        """查询单只股票的明细行（按交易日升序）。

        Args:
            stock_code: 个股代码。
            start: 起始日期（含），None 表示不限。
            end: 截止日期（含），None 表示不限。
            limit: 只取区间内最近的若干行，None 表示不限。

        Returns:
            ORM 行列表，按交易日升序。
        """
        query = self._db.query(self._model).filter(self._model.stock_code == stock_code)
        if start is not None:
            query = query.filter(self._model.trade_date >= start)
        if end is not None:
            query = query.filter(self._model.trade_date <= end)
        query = query.order_by(self._model.trade_date.desc())
        if limit is not None:
            query = query.limit(limit)
        return list(reversed(query.all()))

    def delete_by_code(self, stock_code: str) -> int:
        """删除单只股票的全部行（供全量重拉使用，调用方负责事务）。"""
        result = (
            self._db.query(self._model)
            .filter(self._model.stock_code == stock_code)
            .delete(synchronize_session=False)
        )
        return int(result)

    def bulk_upsert(self, rows: list[dict[str, Any]]) -> int:
        """批量幂等写入，仅在业务字段变化时更新。"""
        if not rows:
            return 0

        def _build(chunk: list[dict[str, Any]]) -> Any:
            """构造单块 ON CONFLICT DO UPDATE 语句。"""
            stmt = pg_insert(self._model).values(chunk)
            business_columns = self._update_columns - {"ingested_at"}
            return stmt.on_conflict_do_update(
                constraint=self._constraint,
                set_={column: getattr(stmt.excluded, column) for column in self._update_columns},
                # ingested_at 每次摄取都会变化，不能参与判定；否则重复修复会
                # 为所有冲突行生成新版本，造成大表和索引持续膨胀。
                where=or_(
                    *[
                        getattr(self._model, column).is_distinct_from(
                            getattr(stmt.excluded, column)
                        )
                        for column in sorted(business_columns)
                    ]
                ),
            )

        for start in range(0, len(rows), _PG_INSERT_CHUNK_SIZE):
            self._db.execute(_build(rows[start : start + _PG_INSERT_CHUNK_SIZE]))
        return len(rows)

    def iter_field_rows(
        self,
        fields: Sequence[str],
        start: date,
        end: date,
        stock_codes: Iterable[str],
    ) -> Iterator[tuple[Any, ...]]:
        """按列投影流式读取区间内指定个股的字段（成分聚合因子面板使用）。

        只取 ``(trade_date, stock_code, *fields)``，按批流式返回，避免把整张表的 ORM
        对象载入内存；个股代码分块查询，控制 IN 列表长度。

        Args:
            fields: 需要的列名（必须是本表的数值列）。
            start: 起始交易日（含）。
            end: 截止交易日（含）。
            stock_codes: 个股代码。

        Yields:
            ``(trade_date, stock_code, field1, field2, ...)`` 元组。
        """
        codes = sorted(set(stock_codes))
        columns = [getattr(self._model, name) for name in fields]
        for offset in range(0, len(codes), _FIELD_QUERY_CODE_CHUNK):
            chunk = codes[offset : offset + _FIELD_QUERY_CODE_CHUNK]
            statement = (
                select(self._model.trade_date, self._model.stock_code, *columns)
                .where(
                    self._model.trade_date >= start,
                    self._model.trade_date <= end,
                    self._model.stock_code.in_(chunk),
                )
                .execution_options(yield_per=50_000)
            )
            yield from self._db.execute(statement)


class StockDailyBasicRepository(_StockDailyRepository):
    """stock_daily_basic 写入门禁。"""

    _model = StockDailyBasicModel
    _constraint = "uq_stock_daily_basic"
    _update_columns = {
        "close",
        "turnover_rate",
        "turnover_rate_f",
        "volume_ratio",
        "pe",
        "pe_ttm",
        "pb",
        "ps",
        "ps_ttm",
        "dv_ratio",
        "dv_ttm",
        "total_share",
        "float_share",
        "free_share",
        "total_mv",
        "circ_mv",
        "limit_status",
        "source",
        "ingested_at",
    }

    def latest_circ_mv(
        self,
        stock_codes: Iterable[str],
        as_of: date,
        lookback_days: int = 30,
    ) -> dict[str, tuple[date, float]]:
        """取每只股票在 as_of 及之前回看窗口内最近一条非空流通市值。

        Args:
            stock_codes: 个股代码。
            as_of: 截止日期（含）。
            lookback_days: 回看自然日数，超出窗口的停牌股视为无市值。

        Returns:
            股票代码 → (交易日, 流通市值万元)；窗口内无数据的股票不出现。
        """
        codes = sorted(set(stock_codes))
        if not codes:
            return {}
        model = StockDailyBasicModel
        start = as_of - timedelta(days=lookback_days)
        result: dict[str, tuple[date, float]] = {}
        for offset in range(0, len(codes), _FIELD_QUERY_CODE_CHUNK):
            chunk = codes[offset : offset + _FIELD_QUERY_CODE_CHUNK]
            statement = (
                select(model.stock_code, model.trade_date, model.circ_mv)
                .where(
                    model.stock_code.in_(chunk),
                    model.trade_date >= start,
                    model.trade_date <= as_of,
                    model.circ_mv.is_not(None),
                )
                .distinct(model.stock_code)
                .order_by(model.stock_code, model.trade_date.desc())
            )
            for stock_code, trade_date, circ_mv in self._db.execute(statement):
                result[stock_code] = (trade_date, float(circ_mv))
        return result


class StockMoneyflowRepository(_StockDailyRepository):
    """stock_moneyflow 写入门禁。"""

    _model = StockMoneyflowModel
    _constraint = "uq_stock_moneyflow"
    _update_columns = {
        "buy_sm_vol",
        "buy_sm_amount",
        "sell_sm_vol",
        "sell_sm_amount",
        "buy_md_vol",
        "buy_md_amount",
        "sell_md_vol",
        "sell_md_amount",
        "buy_lg_vol",
        "buy_lg_amount",
        "sell_lg_vol",
        "sell_lg_amount",
        "buy_elg_vol",
        "buy_elg_amount",
        "sell_elg_vol",
        "sell_elg_amount",
        "net_mf_vol",
        "net_mf_amount",
        "source",
        "ingested_at",
    }
