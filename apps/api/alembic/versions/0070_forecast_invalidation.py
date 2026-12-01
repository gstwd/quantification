"""预测周期增加结构化推翻记录列。

Revision ID: 0070_forecast_invalidation
Revises: 0069_market_forecast_experience
Create Date: 2026-12-01
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0070_forecast_invalidation"
down_revision = "0069_market_forecast_experience"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """为预测周期增加推翻日期与触发详情（可空，存量行为空）。"""
    op.add_column(
        "market_forecast_horizon",
        sa.Column(
            "invalidated_on",
            sa.Date(),
            nullable=True,
            comment="结构化推翻条件首次触发的交易日",
        ),
    )
    op.add_column(
        "market_forecast_horizon",
        sa.Column(
            "invalidation_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
            comment="推翻触发的规则序号与特征值",
        ),
    )


def downgrade() -> None:
    """删除推翻记录列。"""
    op.drop_column("market_forecast_horizon", "invalidation_json")
    op.drop_column("market_forecast_horizon", "invalidated_on")
