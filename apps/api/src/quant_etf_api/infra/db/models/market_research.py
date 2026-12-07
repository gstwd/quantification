"""个人市场预测持久化模型。"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from quant_etf_api.infra.db.base import Base
from quant_etf_api.infra.time import utcnow_aware


class MarketForecastRunModel(Base):
    """个人市场预测的不可变修订运行。"""

    __tablename__ = "market_forecast_run"
    __table_args__ = (
        UniqueConstraint(
            "as_of_trade_date",
            "revision_no",
            name="uq_market_forecast_run_revision",
        ),
        Index("ix_market_forecast_run_date", "as_of_trade_date"),
        Index(
            "uq_market_forecast_run_published",
            "as_of_trade_date",
            unique=True,
            postgresql_where=text("status = 'published'"),
        ),
    )

    forecast_id: Mapped[str] = mapped_column(String(64), primary_key=True, comment="预测运行 ID")
    as_of_trade_date: Mapped[date] = mapped_column(Date, nullable=False, comment="基准交易日")
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False, comment="同日修订号")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, comment="published / superseded"
    )
    daily_report_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("market_daily_report.report_id", ondelete="RESTRICT"),
        nullable=False,
        comment="绑定日报 ID",
    )
    fact_snapshot_hash: Mapped[str] = mapped_column(
        String(64), nullable=False, comment="日报事实快照哈希"
    )
    feature_snapshot_hash: Mapped[str] = mapped_column(
        String(64), nullable=False, comment="预测特征包哈希"
    )
    readiness_status: Mapped[str] = mapped_column(
        String(16), nullable=False, comment="ready / partial"
    )
    generator_version: Mapped[str] = mapped_column(
        String(64), nullable=False, comment="预测内容生成器版本"
    )
    payload_version: Mapped[str] = mapped_column(
        String(32), nullable=False, comment="预测内容契约版本"
    )
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, comment="生成时间（UTC）"
    )
    published_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow_aware, nullable=False, comment="发布时间（UTC）"
    )
    verdict_title: Mapped[str] = mapped_column(String(240), nullable=False, comment="总标题")
    content_json: Mapped[dict] = mapped_column(JSONB, nullable=False, comment="完整预测内容")
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, comment="内容 SHA-256")


class MarketForecastHorizonModel(Base):
    """单个预测周期的结构化记录。"""

    __tablename__ = "market_forecast_horizon"
    __table_args__ = (
        UniqueConstraint(
            "forecast_id",
            "horizon_key",
            name="uq_market_forecast_horizon",
        ),
        Index("ix_market_forecast_horizon_chain", "chain_id"),
        Index("ix_market_forecast_horizon_period", "horizon_key", "target_end_date"),
    )

    horizon_id: Mapped[str] = mapped_column(String(64), primary_key=True, comment="周期记录 ID")
    forecast_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("market_forecast_run.forecast_id", ondelete="CASCADE"),
        nullable=False,
        comment="预测运行 ID",
    )
    horizon_key: Mapped[str] = mapped_column(String(16), nullable=False, comment="预测周期")
    chain_id: Mapped[str] = mapped_column(String(64), nullable=False, comment="连续判断链 ID")
    previous_horizon_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("market_forecast_horizon.horizon_id", ondelete="SET NULL"),
        comment="上一周期记录 ID",
    )
    target_start_date: Mapped[date] = mapped_column(Date, nullable=False, comment="目标开始日期")
    target_end_date: Mapped[date] = mapped_column(Date, nullable=False, comment="目标结束日期")
    direction: Mapped[str] = mapped_column(String(16), nullable=False, comment="方向")
    base_probability_pct: Mapped[float] = mapped_column(
        Float, nullable=False, comment="技术基础方向概率"
    )
    direction_probability_pct: Mapped[float] = mapped_column(
        Float, nullable=False, comment="最终方向概率"
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, comment="pending / resolved / invalidated / unscorable"
    )
    content_json: Mapped[dict] = mapped_column(JSONB, nullable=False, comment="周期完整内容")
    invalidated_on: Mapped[date | None] = mapped_column(
        Date, nullable=True, comment="结构化推翻条件首次触发的交易日"
    )
    invalidation_json: Mapped[dict | None] = mapped_column(
        JSONB, nullable=True, comment="推翻触发的规则序号与特征值"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow_aware, nullable=False, comment="创建时间（UTC）"
    )


class MarketForecastRevisionModel(Base):
    """判断链事件。"""

    __tablename__ = "market_forecast_revision"
    __table_args__ = (
        Index("ix_market_forecast_revision_horizon", "horizon_id"),
        Index("ix_market_forecast_revision_chain", "chain_id"),
    )

    revision_id: Mapped[str] = mapped_column(String(64), primary_key=True, comment="判断链事件 ID")
    forecast_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("market_forecast_run.forecast_id", ondelete="CASCADE"),
        nullable=False,
        comment="预测运行 ID",
    )
    horizon_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("market_forecast_horizon.horizon_id", ondelete="CASCADE"),
        nullable=False,
        comment="当前周期记录 ID",
    )
    chain_id: Mapped[str] = mapped_column(String(64), nullable=False, comment="判断链 ID")
    previous_horizon_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("market_forecast_horizon.horizon_id", ondelete="SET NULL"),
        comment="上一周期记录 ID",
    )
    action: Mapped[str] = mapped_column(String(16), nullable=False, comment="判断链动作")
    title: Mapped[str] = mapped_column(String(240), nullable=False, comment="动作标题")
    reason: Mapped[str] = mapped_column(Text, nullable=False, comment="动作原因")
    is_branch_start: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, comment="是否新链起点"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow_aware, nullable=False, comment="记录时间（UTC）"
    )


class MarketForecastOutcomeModel(Base):
    """预测周期到期后的确定性结算。"""

    __tablename__ = "market_forecast_outcome"
    __table_args__ = (
        UniqueConstraint("horizon_id", name="uq_market_forecast_outcome_horizon"),
    )

    outcome_id: Mapped[str] = mapped_column(String(64), primary_key=True, comment="结算 ID")
    horizon_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("market_forecast_horizon.horizon_id", ondelete="CASCADE"),
        nullable=False,
        comment="预测周期记录 ID",
    )
    result_status: Mapped[str] = mapped_column(
        String(24), nullable=False, comment="hit / partial / miss / invalidated / unscorable"
    )
    actual_return_pct: Mapped[float | None] = mapped_column(Float, comment="期末收益")
    max_return_pct: Mapped[float | None] = mapped_column(Float, comment="期间最大收益")
    min_return_pct: Mapped[float | None] = mapped_column(Float, comment="期间最小收益")
    max_drawdown_pct: Mapped[float | None] = mapped_column(Float, comment="期间最大回撤")
    relative_return_pct: Mapped[float | None] = mapped_column(Float, comment="相对基准收益")
    direction_hit: Mapped[bool | None] = mapped_column(Boolean, comment="方向是否命中")
    range_hit: Mapped[bool | None] = mapped_column(Boolean, comment="区间是否命中")
    brier_score: Mapped[float | None] = mapped_column(Float, comment="方向概率 Brier 分数")
    metrics_json: Mapped[dict] = mapped_column(JSONB, nullable=False, comment="扩展结果")
    resolved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow_aware, nullable=False, comment="结算时间（UTC）"
    )
