"""移除经验卡体系：删除经验卡四张表、预测表上的经验列与存量预测内容中的经验键。

经验卡不再参与个人预测，经验库已清空。存量预测 ``content_json`` 中的
``experience_snapshots`` / ``experience_library_hash`` / ``experience_adjustment_pct`` /
``conflict_flag``（含 v1 内容 ``horizons[]`` 内的同名键）一并删除，使存量预测能按
不含经验字段的严格 schema 读取。存量 ``content_hash`` 与清理后的内容不再逐位一致，
它只用于同日幂等发布比较。

downgrade 重建空表与带缺省值的列；已删除的 JSON 键不可恢复。

Revision ID: 0074_drop_market_experience
Revises: 0073_industry_bar_unit_comments
Create Date: 2026-12-07
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0074_drop_market_experience"
down_revision = "0073_industry_bar_unit_comments"
branch_labels = None
depends_on = None

_EXPERIENCE_KEYS = (
    "array['experience_snapshots','experience_library_hash',"
    "'experience_adjustment_pct','conflict_flag']"
)


def _strip_sql(table: str) -> str:
    """生成删除顶层与 ``horizons[]`` 元素内经验键的 UPDATE 语句。"""
    stripped = f"content_json - {_EXPERIENCE_KEYS}"
    return f"""
        UPDATE {table}
        SET content_json = CASE
            WHEN jsonb_typeof(content_json -> 'horizons') = 'array' THEN jsonb_set(
                {stripped},
                '{{horizons}}',
                (
                    SELECT coalesce(jsonb_agg(h.elem - {_EXPERIENCE_KEYS} ORDER BY h.ord), '[]'::jsonb)
                    FROM jsonb_array_elements(content_json -> 'horizons')
                        WITH ORDINALITY AS h(elem, ord)
                )
            )
            ELSE {stripped}
        END
        WHERE content_json::text LIKE '%experience%'
           OR content_json::text LIKE '%conflict_flag%'
    """


def upgrade() -> None:
    """删除经验表与经验列，清理存量预测内容中的经验键。"""
    op.drop_index("ix_market_experience_case_date", table_name="market_experience_case")
    op.drop_index("ix_market_experience_case_card", table_name="market_experience_case")
    op.drop_table("market_experience_case")
    op.drop_index("ix_market_experience_promotion_date", table_name="market_experience_promotion")
    op.drop_index("ix_market_experience_promotion_card", table_name="market_experience_promotion")
    op.drop_table("market_experience_promotion")
    op.drop_index("ix_market_experience_version_card", table_name="market_experience_version")
    op.drop_table("market_experience_version")
    op.drop_index("ix_market_experience_card_updated", table_name="market_experience_card")
    op.drop_index("ix_market_experience_card_maturity", table_name="market_experience_card")
    op.drop_table("market_experience_card")

    op.drop_column("market_forecast_run", "experience_library_hash")
    op.drop_column("market_forecast_horizon", "experience_adjustment_pct")
    op.drop_column("market_forecast_horizon", "conflict_flag")

    op.execute(_strip_sql("market_forecast_run"))
    op.execute(_strip_sql("market_forecast_horizon"))


def downgrade() -> None:
    """重建空经验表与带缺省值的经验列；已删除的 JSON 键不恢复。"""
    op.add_column(
        "market_forecast_run",
        sa.Column(
            "experience_library_hash",
            sa.String(length=64),
            server_default=sa.text("''"),
            nullable=False,
        ),
    )
    op.add_column(
        "market_forecast_horizon",
        sa.Column(
            "experience_adjustment_pct",
            sa.Float(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.add_column(
        "market_forecast_horizon",
        sa.Column("conflict_flag", sa.Boolean(), server_default=sa.text("FALSE"), nullable=False),
    )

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
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        comment="个人经验卡稳定身份与当前状态",
    )
    op.create_index("ix_market_experience_card_maturity", "market_experience_card", ["maturity"])
    op.create_index("ix_market_experience_card_updated", "market_experience_card", ["updated_at"])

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
            "future_factor_candidates", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column(
            "evidence_snapshot_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column("change_summary", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["experience_id"], ["market_experience_card.experience_id"], ondelete="CASCADE"
        ),
        sa.UniqueConstraint("experience_id", "version_no", name="uq_market_experience_version"),
        comment="不可变经验卡版本",
    )
    op.create_index(
        "ix_market_experience_version_card", "market_experience_version", ["experience_id"]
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
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["experience_id"], ["market_experience_card.experience_id"], ondelete="CASCADE"
        ),
        comment="人工确认的经验成熟度变化事件",
    )
    op.create_index(
        "ix_market_experience_promotion_card", "market_experience_promotion", ["experience_id"]
    )
    op.create_index(
        "ix_market_experience_promotion_date", "market_experience_promotion", ["created_at"]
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
            "outcome_status",
            sa.String(length=16),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column("outcome_values", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["experience_id"], ["market_experience_card.experience_id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["forecast_horizon_id"], ["market_forecast_horizon.horizon_id"], ondelete="SET NULL"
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
        "ix_market_experience_case_card", "market_experience_case", ["experience_id", "version_no"]
    )
    op.create_index("ix_market_experience_case_date", "market_experience_case", ["occurrence_date"])
