"""个人市场预测的数据库查询和事务内写入。"""

from __future__ import annotations

from datetime import date

from sqlalchemy import func
from sqlalchemy.orm import Session

from quant_etf_api.infra.db.models.market_research import (
    MarketForecastHorizonModel,
    MarketForecastOutcomeModel,
    MarketForecastRevisionModel,
    MarketForecastRunModel,
)


class MarketForecastRepository:
    """封装市场预测查询与写入。"""

    def __init__(self, db: Session) -> None:
        """初始化仓库。"""
        self._db = db

    def latest_published(
        self,
        as_of_trade_date: date,
        revision_no: int | None = None,
    ) -> MarketForecastRunModel | None:
        """读取指定日期的已发布预测或历史修订。"""
        query = self._db.query(MarketForecastRunModel).filter(
            MarketForecastRunModel.as_of_trade_date == as_of_trade_date
        )
        if revision_no is not None:
            query = query.filter(MarketForecastRunModel.revision_no == revision_no)
        else:
            query = query.filter(MarketForecastRunModel.status == "published")
        return query.one_or_none()

    def list_runs(self, limit: int) -> list[MarketForecastRunModel]:
        """读取已发布预测摘要行。"""
        return (
            self._db.query(MarketForecastRunModel)
            .filter(MarketForecastRunModel.status == "published")
            .order_by(
                MarketForecastRunModel.as_of_trade_date.desc(),
                MarketForecastRunModel.revision_no.desc(),
            )
            .limit(limit)
            .all()
        )

    def get_run(self, forecast_id: str) -> MarketForecastRunModel | None:
        """按 ID 读取预测运行。"""
        return (
            self._db.query(MarketForecastRunModel)
            .filter(MarketForecastRunModel.forecast_id == forecast_id)
            .one_or_none()
        )

    def list_horizons(self, forecast_id: str) -> list[MarketForecastHorizonModel]:
        """读取预测运行的全部周期。"""
        return (
            self._db.query(MarketForecastHorizonModel)
            .filter(MarketForecastHorizonModel.forecast_id == forecast_id)
            .order_by(MarketForecastHorizonModel.horizon_key)
            .all()
        )

    def latest_horizon(
        self,
        horizon_key: str,
        as_of_trade_date: date,
    ) -> MarketForecastHorizonModel | None:
        """读取某周期在基准日之前最近的一条预测。"""
        return (
            self._db.query(MarketForecastHorizonModel)
            .join(
                MarketForecastRunModel,
                MarketForecastRunModel.forecast_id == MarketForecastHorizonModel.forecast_id,
            )
            .filter(
                MarketForecastHorizonModel.horizon_key == horizon_key,
                MarketForecastRunModel.as_of_trade_date < as_of_trade_date,
                MarketForecastRunModel.status.in_(("published", "superseded")),
            )
            .order_by(
                MarketForecastRunModel.as_of_trade_date.desc(),
                MarketForecastRunModel.revision_no.desc(),
            )
            .first()
        )

    def list_recent_published_horizons(
        self,
        horizon_key: str,
        as_of_trade_date: date,
        limit: int,
    ) -> list[tuple[MarketForecastRunModel, MarketForecastHorizonModel]]:
        """按基准日倒序读取截至某日的已发布预测周期（每个基准日只取当前发布版本）。"""
        return (
            self._db.query(MarketForecastRunModel, MarketForecastHorizonModel)
            .join(
                MarketForecastHorizonModel,
                MarketForecastRunModel.forecast_id == MarketForecastHorizonModel.forecast_id,
            )
            .filter(
                MarketForecastHorizonModel.horizon_key == horizon_key,
                MarketForecastRunModel.as_of_trade_date <= as_of_trade_date,
                MarketForecastRunModel.status == "published",
            )
            .order_by(MarketForecastRunModel.as_of_trade_date.desc())
            .limit(limit)
            .all()
        )

    def list_due_horizons(self, as_of_trade_date: date) -> list[MarketForecastHorizonModel]:
        """读取已发布预测中已到期但尚未结算的周期（含到期前已被推翻的周期）。

        被新修订取代的预测不结算，避免同一基准日的判断在成绩单里重复计数。
        """
        return (
            self._db.query(MarketForecastHorizonModel)
            .join(
                MarketForecastRunModel,
                MarketForecastRunModel.forecast_id == MarketForecastHorizonModel.forecast_id,
            )
            .outerjoin(
                MarketForecastOutcomeModel,
                MarketForecastOutcomeModel.horizon_id
                == MarketForecastHorizonModel.horizon_id,
            )
            .filter(
                MarketForecastRunModel.status == "published",
                MarketForecastHorizonModel.target_end_date <= as_of_trade_date,
                MarketForecastHorizonModel.status.in_(("pending", "invalidated")),
                MarketForecastOutcomeModel.outcome_id.is_(None),
            )
            .order_by(MarketForecastHorizonModel.target_end_date)
            .all()
        )

    def list_open_horizons(self, as_of_trade_date: date) -> list[MarketForecastHorizonModel]:
        """读取已发布预测中已开始、尚未推翻也未结算的周期，用于逐日判定推翻条件。"""
        return (
            self._db.query(MarketForecastHorizonModel)
            .join(
                MarketForecastRunModel,
                MarketForecastRunModel.forecast_id == MarketForecastHorizonModel.forecast_id,
            )
            .filter(
                MarketForecastRunModel.status == "published",
                MarketForecastHorizonModel.status == "pending",
                MarketForecastHorizonModel.target_start_date < as_of_trade_date,
            )
            .order_by(MarketForecastHorizonModel.target_start_date)
            .all()
        )

    def list_scored_outcomes(
        self,
        horizon_key: str | None = None,
    ) -> list[tuple[MarketForecastOutcomeModel, MarketForecastHorizonModel]]:
        """读取已发布预测的全部结算结果及其周期，供成绩单统计。"""
        query = (
            self._db.query(MarketForecastOutcomeModel, MarketForecastHorizonModel)
            .join(
                MarketForecastHorizonModel,
                MarketForecastHorizonModel.horizon_id == MarketForecastOutcomeModel.horizon_id,
            )
            .join(
                MarketForecastRunModel,
                MarketForecastRunModel.forecast_id == MarketForecastHorizonModel.forecast_id,
            )
            .filter(MarketForecastRunModel.status == "published")
        )
        if horizon_key is not None:
            query = query.filter(MarketForecastHorizonModel.horizon_key == horizon_key)
        return query.order_by(MarketForecastHorizonModel.target_end_date).all()

    def get_horizon(self, horizon_id: str) -> MarketForecastHorizonModel | None:
        """按 ID 读取预测周期。"""
        return (
            self._db.query(MarketForecastHorizonModel)
            .filter(MarketForecastHorizonModel.horizon_id == horizon_id)
            .one_or_none()
        )

    def list_chain_horizons(
        self, chain_id: str, limit: int = 30
    ) -> list[MarketForecastHorizonModel]:
        """按时间倒序读取一条判断链。"""
        return (
            self._db.query(MarketForecastHorizonModel)
            .join(
                MarketForecastRunModel,
                MarketForecastRunModel.forecast_id == MarketForecastHorizonModel.forecast_id,
            )
            .filter(MarketForecastHorizonModel.chain_id == chain_id)
            .order_by(MarketForecastRunModel.as_of_trade_date.desc())
            .limit(limit)
            .all()
        )

    def list_outcomes(self, forecast_id: str) -> list[MarketForecastOutcomeModel]:
        """读取一次预测的全部结算结果。"""
        return (
            self._db.query(MarketForecastOutcomeModel)
            .join(
                MarketForecastHorizonModel,
                MarketForecastHorizonModel.horizon_id
                == MarketForecastOutcomeModel.horizon_id,
            )
            .filter(MarketForecastHorizonModel.forecast_id == forecast_id)
            .order_by(MarketForecastOutcomeModel.resolved_at)
            .all()
        )

    def list_revisions(
        self,
        forecast_id: str,
        horizon_key: str | None = None,
    ) -> list[MarketForecastRevisionModel]:
        """读取预测判断链事件。"""
        query = self._db.query(MarketForecastRevisionModel).filter(
            MarketForecastRevisionModel.forecast_id == forecast_id
        )
        if horizon_key:
            query = query.join(
                MarketForecastHorizonModel,
                MarketForecastHorizonModel.horizon_id
                == MarketForecastRevisionModel.horizon_id,
            ).filter(MarketForecastHorizonModel.horizon_key == horizon_key)
        return query.order_by(MarketForecastRevisionModel.created_at).all()

    def get_revision_for_horizon(
        self, horizon_id: str
    ) -> MarketForecastRevisionModel | None:
        """读取某个预测周期对应的判断链事件。"""
        return (
            self._db.query(MarketForecastRevisionModel)
            .filter(MarketForecastRevisionModel.horizon_id == horizon_id)
            .one_or_none()
        )

    def next_revision(self, as_of_trade_date: date) -> int:
        """返回同日下一预测修订号。"""
        current = (
            self._db.query(func.max(MarketForecastRunModel.revision_no))
            .filter(MarketForecastRunModel.as_of_trade_date == as_of_trade_date)
            .scalar()
        )
        return int(current or 0) + 1

    def supersede_published(self, as_of_trade_date: date) -> None:
        """将同日现有预测标记为历史版本。"""
        self._db.query(MarketForecastRunModel).filter(
            MarketForecastRunModel.as_of_trade_date == as_of_trade_date,
            MarketForecastRunModel.status == "published",
        ).update(
            {MarketForecastRunModel.status: "superseded"},
            synchronize_session=False,
        )

    def add_run(self, run: MarketForecastRunModel) -> None:
        """加入预测运行。"""
        self._db.add(run)

    def add_horizon(self, horizon: MarketForecastHorizonModel) -> None:
        """加入预测周期。"""
        self._db.add(horizon)

    def add_revision(self, revision: MarketForecastRevisionModel) -> None:
        """加入判断链事件。"""
        self._db.add(revision)

    def add_outcome(self, outcome: MarketForecastOutcomeModel) -> None:
        """加入预测结算。"""
        self._db.add(outcome)

    def commit(self) -> None:
        """提交事务。"""
        self._db.commit()

    def rollback(self) -> None:
        """回滚事务。"""
        self._db.rollback()

    def flush(self) -> None:
        """刷新事务。"""
        self._db.flush()
