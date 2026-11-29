"""新增个人市场预测与经验卡表。

Revision ID: 0069_market_forecast_experience
Revises: 0068_market_daily_report
Create Date: 2026-11-29
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0069_market_forecast_experience"
down_revision = "0068_market_daily_report"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """创建经验卡、预测运行、周期、判断链与结算表。"""
    op.create_table(
        "market_experience_card",
        sa.Column("experience_id", sa.String(length=64), primary_key=True),
        sa.Column("title", sa.String(length=240), nullable=False),
        sa.Column("current_version_no", sa.Integer(), nullable=False),
        sa.Column("maturity", sa.String(length=16), nullable=False),
        sa.Column("applicability", sa.String(length=16), nullable=False),
        sa.Column("horizons", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("scope", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("tags", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        comment="个人经验卡稳定身份与当前状态",
    )
    op.create_index(
        "ix_market_experience_card_maturity",
        "market_experience_card",
        ["maturity"],
        unique=False,
    )
    op.create_index(
        "ix_market_experience_card_updated",
        "market_experience_card",
        ["updated_at"],
        unique=False,
    )

    op.create_table(
        "market_experience_version",
        sa.Column("version_id", sa.String(length=64), primary_key=True),
        sa.Column("experience_id", sa.String(length=64), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("raw_insight", sa.Text(), nullable=False),
        sa.Column("current_rule", sa.Text(), nullable=False),
        sa.Column("rule_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("trigger_conditions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("outcome_definition", sa.Text(), nullable=False),
        sa.Column("historical_logic", sa.Text(), nullable=False),
        sa.Column("counterexamples", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "future_factor_candidates",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "evidence_snapshot_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("change_summary", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["experience_id"],
            ["market_experience_card.experience_id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "experience_id", "version_no", name="uq_market_experience_version"
        ),
        comment="不可变经验卡版本",
    )
    op.create_index(
        "ix_market_experience_version_card",
        "market_experience_version",
        ["experience_id"],
        unique=False,
    )

    op.create_table(
        "market_forecast_run",
        sa.Column("forecast_id", sa.String(length=64), primary_key=True),
        sa.Column("as_of_trade_date", sa.Date(), nullable=False),
        sa.Column("revision_no", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("daily_report_id", sa.String(length=64), nullable=False),
        sa.Column("fact_snapshot_hash", sa.String(length=64), nullable=False),
        sa.Column("feature_snapshot_hash", sa.String(length=64), nullable=False),
        sa.Column("experience_library_hash", sa.String(length=64), nullable=False),
        sa.Column("readiness_status", sa.String(length=16), nullable=False),
        sa.Column("generator_version", sa.String(length=64), nullable=False),
        sa.Column("payload_version", sa.String(length=32), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "published_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("verdict_title", sa.String(length=240), nullable=False),
        sa.Column("content_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(
            ["daily_report_id"],
            ["market_daily_report.report_id"],
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "as_of_trade_date", "revision_no", name="uq_market_forecast_run_revision"
        ),
        comment="个人市场预测不可变修订运行",
    )
    op.create_index(
        "ix_market_forecast_run_date",
        "market_forecast_run",
        ["as_of_trade_date"],
        unique=False,
    )
    op.create_index(
        "uq_market_forecast_run_published",
        "market_forecast_run",
        ["as_of_trade_date"],
        unique=True,
        postgresql_where=sa.text("status = 'published'"),
    )

    op.create_table(
        "market_forecast_horizon",
        sa.Column("horizon_id", sa.String(length=64), primary_key=True),
        sa.Column("forecast_id", sa.String(length=64), nullable=False),
        sa.Column("horizon_key", sa.String(length=16), nullable=False),
        sa.Column("chain_id", sa.String(length=64), nullable=False),
        sa.Column("previous_horizon_id", sa.String(length=64), nullable=True),
        sa.Column("target_start_date", sa.Date(), nullable=False),
        sa.Column("target_end_date", sa.Date(), nullable=False),
        sa.Column("direction", sa.String(length=16), nullable=False),
        sa.Column("base_probability_pct", sa.Float(), nullable=False),
        sa.Column("experience_adjustment_pct", sa.Float(), nullable=False),
        sa.Column("direction_probability_pct", sa.Float(), nullable=False),
        sa.Column("conflict_flag", sa.Boolean(), server_default=sa.text("FALSE"), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("content_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["forecast_id"], ["market_forecast_run.forecast_id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["previous_horizon_id"],
            ["market_forecast_horizon.horizon_id"],
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint(
            "forecast_id", "horizon_key", name="uq_market_forecast_horizon"
        ),
        comment="单个预测周期的结构化记录",
    )
    op.create_index(
        "ix_market_forecast_horizon_chain",
        "market_forecast_horizon",
        ["chain_id"],
        unique=False,
    )
    op.create_index(
        "ix_market_forecast_horizon_period",
        "market_forecast_horizon",
        ["horizon_key", "target_end_date"],
        unique=False,
    )

    op.create_table(
        "market_experience_promotion",
        sa.Column("promotion_id", sa.String(length=64), primary_key=True),
        sa.Column("experience_id", sa.String(length=64), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("from_maturity", sa.String(length=16), nullable=False),
        sa.Column("to_maturity", sa.String(length=16), nullable=False),
        sa.Column("evidence_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("approved_by", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["experience_id"],
            ["market_experience_card.experience_id"],
            ondelete="CASCADE",
        ),
        comment="人工确认的经验成熟度变化事件",
    )
    op.create_index(
        "ix_market_experience_promotion_card",
        "market_experience_promotion",
        ["experience_id"],
        unique=False,
    )
    op.create_index(
        "ix_market_experience_promotion_date",
        "market_experience_promotion",
        ["created_at"],
        unique=False,
    )

    op.create_table(
        "market_forecast_revision",
        sa.Column("revision_id", sa.String(length=64), primary_key=True),
        sa.Column("forecast_id", sa.String(length=64), nullable=False),
        sa.Column("horizon_id", sa.String(length=64), nullable=False),
        sa.Column("chain_id", sa.String(length=64), nullable=False),
        sa.Column("previous_horizon_id", sa.String(length=64), nullable=True),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("title", sa.String(length=240), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("is_branch_start", sa.Boolean(), server_default=sa.text("FALSE"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["forecast_id"], ["market_forecast_run.forecast_id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["horizon_id"], ["market_forecast_horizon.horizon_id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["previous_horizon_id"],
            ["market_forecast_horizon.horizon_id"],
            ondelete="SET NULL",
        ),
        comment="按周期记录延续、调整、推翻与重建",
    )
    op.create_index(
        "ix_market_forecast_revision_horizon",
        "market_forecast_revision",
        ["horizon_id"],
        unique=False,
    )
    op.create_index(
        "ix_market_forecast_revision_chain",
        "market_forecast_revision",
        ["chain_id"],
        unique=False,
    )

    op.create_table(
        "market_experience_case",
        sa.Column("case_id", sa.String(length=64), primary_key=True),
        sa.Column("experience_id", sa.String(length=64), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("forecast_horizon_id", sa.String(length=64), nullable=True),
        sa.Column("horizon_key", sa.String(length=16), nullable=False),
        sa.Column("occurrence_date", sa.Date(), nullable=False),
        sa.Column("case_kind", sa.String(length=16), nullable=False),
        sa.Column("trigger_state", sa.String(length=16), nullable=False),
        sa.Column("trigger_values", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "used_in_prediction", sa.Boolean(), server_default=sa.text("FALSE"), nullable=False
        ),
        sa.Column("adjustment_pct", sa.Float(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "outcome_status", sa.String(length=16), server_default=sa.text("'pending'"), nullable=False
        ),
        sa.Column("outcome_values", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["experience_id"],
            ["market_experience_card.experience_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["forecast_horizon_id"],
            ["market_forecast_horizon.horizon_id"],
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint(
            "forecast_horizon_id",
            "experience_id",
            "version_no",
            name="uq_market_experience_case_forecast_snapshot",
        ),
        comment="经验历史样本、预测快照与到期结果",
    )
    op.create_index(
        "ix_market_experience_case_card",
        "market_experience_case",
        ["experience_id", "version_no"],
        unique=False,
    )
    op.create_index(
        "ix_market_experience_case_date",
        "market_experience_case",
        ["occurrence_date"],
        unique=False,
    )

    op.create_table(
        "market_forecast_outcome",
        sa.Column("outcome_id", sa.String(length=64), primary_key=True),
        sa.Column("horizon_id", sa.String(length=64), nullable=False),
        sa.Column("result_status", sa.String(length=24), nullable=False),
        sa.Column("actual_return_pct", sa.Float(), nullable=True),
        sa.Column("max_return_pct", sa.Float(), nullable=True),
        sa.Column("min_return_pct", sa.Float(), nullable=True),
        sa.Column("max_drawdown_pct", sa.Float(), nullable=True),
        sa.Column("relative_return_pct", sa.Float(), nullable=True),
        sa.Column("direction_hit", sa.Boolean(), nullable=True),
        sa.Column("range_hit", sa.Boolean(), nullable=True),
        sa.Column("brier_score", sa.Float(), nullable=True),
        sa.Column("metrics_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "resolved_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["horizon_id"], ["market_forecast_horizon.horizon_id"], ondelete="CASCADE"
        ),
        sa.UniqueConstraint("horizon_id", name="uq_market_forecast_outcome_horizon"),
        comment="预测周期到期后的确定性结算",
    )


def downgrade() -> None:
    """删除个人市场预测与经验卡表。"""
    op.drop_table("market_forecast_outcome")
    op.drop_index("ix_market_experience_case_date", table_name="market_experience_case")
    op.drop_index("ix_market_experience_case_card", table_name="market_experience_case")
    op.drop_table("market_experience_case")
    op.drop_index(
        "ix_market_forecast_revision_chain", table_name="market_forecast_revision"
    )
    op.drop_index(
        "ix_market_forecast_revision_horizon", table_name="market_forecast_revision"
    )
    op.drop_table("market_forecast_revision")
    op.drop_index(
        "ix_market_experience_promotion_date",
        table_name="market_experience_promotion",
    )
    op.drop_index(
        "ix_market_experience_promotion_card",
        table_name="market_experience_promotion",
    )
    op.drop_table("market_experience_promotion")
    op.drop_index(
        "ix_market_forecast_horizon_period",
        table_name="market_forecast_horizon",
    )
    op.drop_index(
        "ix_market_forecast_horizon_chain", table_name="market_forecast_horizon"
    )
    op.drop_table("market_forecast_horizon")
    op.drop_index(
        "uq_market_forecast_run_published", table_name="market_forecast_run"
    )
    op.drop_index("ix_market_forecast_run_date", table_name="market_forecast_run")
    op.drop_table("market_forecast_run")
    op.drop_index(
        "ix_market_experience_version_card",
        table_name="market_experience_version",
    )
    op.drop_table("market_experience_version")
    op.drop_index(
        "ix_market_experience_card_updated", table_name="market_experience_card"
    )
    op.drop_index(
        "ix_market_experience_card_maturity", table_name="market_experience_card"
    )
    op.drop_table("market_experience_card")
