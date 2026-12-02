"""申万行业日线 volume / turnover 列注释补充单位（亿股 / 亿元）。

行业日线沿用申万上游口径，与 index_daily_bar 的手 / 元不同；只改列注释，不改数据。

Revision ID: 0073_industry_bar_unit_comments
Revises: 0072_stock_panel_covering_indexes
Create Date: 2026-12-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0073_industry_bar_unit_comments"
down_revision = "0072_stock_panel_covering_indexes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """写入带单位的列注释。"""
    op.alter_column(
        "industry_daily_bar",
        "volume",
        existing_type=sa.Float(),
        comment="成交量，单位 亿股",
        existing_comment="成交量",
    )
    op.alter_column(
        "industry_daily_bar",
        "turnover",
        existing_type=sa.Float(),
        comment="成交额，单位 亿元",
        existing_comment="成交额",
    )


def downgrade() -> None:
    """恢复不带单位的列注释。"""
    op.alter_column(
        "industry_daily_bar",
        "volume",
        existing_type=sa.Float(),
        comment="成交量",
        existing_comment="成交量，单位 亿股",
    )
    op.alter_column(
        "industry_daily_bar",
        "turnover",
        existing_type=sa.Float(),
        comment="成交额",
        existing_comment="成交额，单位 亿元",
    )
