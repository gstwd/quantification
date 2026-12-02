"""因子模板增加星标列。

Revision ID: 0071_factor_definition_starred
Revises: 0070_forecast_invalidation
Create Date: 2026-12-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0071_factor_definition_starred"
down_revision = "0070_forecast_invalidation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """在 factor_definition 表添加 is_starred 列，存量模板默认不星标。"""
    op.add_column(
        "factor_definition",
        sa.Column(
            "is_starred",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
            comment="是否星标；指数详情 K 线图默认展示星标因子，用户维护，模板同步不改写",
        ),
    )


def downgrade() -> None:
    """移除 is_starred 列。"""
    op.drop_column("factor_definition", "is_starred")
