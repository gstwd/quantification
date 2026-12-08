"""新增宽基 ETF 持有人结构表 etf_holder_structure（国家队持仓量估算的半年度锚点）。

基金半年报 / 年报披露的机构持有比例与期末总份额，按 ETF + 报告期唯一。只新增表，不改动
已有数据；downgrade 删除该表。

Revision ID: 0076_etf_holder_structure
Revises: 0075_personal_forecast_single_period
Create Date: 2026-12-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0076_etf_holder_structure"
down_revision = "0075_personal_forecast_single_period"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """创建 etf_holder_structure。"""
    op.create_table(
        "etf_holder_structure",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False, comment="自增主键"),
        sa.Column(
            "ts_code",
            sa.String(length=16),
            nullable=False,
            comment="ETF 的 Tushare 代码，如 510300.SH",
        ),
        sa.Column(
            "period_end", sa.Date(), nullable=False, comment="报告期末（6 月 30 日或 12 月 31 日）"
        ),
        sa.Column("inst_ratio", sa.Float(), nullable=False, comment="机构持有比例，0–1"),
        sa.Column("total_share", sa.Float(), nullable=False, comment="期末总份额，单位 亿份"),
        sa.Column(
            "period_close",
            sa.Float(),
            nullable=True,
            comment="不晚于报告期末的最近交易日收盘价，单位 元",
        ),
        sa.Column("source", sa.String(length=32), nullable=False, comment="数据来源：eastmoney"),
        sa.Column(
            "ingested_at",
            sa.DateTime(timezone=True),
            nullable=True,
            comment="数据入库时间（UTC）",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("ts_code", "period_end", name="uq_etf_holder_structure"),
    )


def downgrade() -> None:
    """删除 etf_holder_structure。"""
    op.drop_table("etf_holder_structure")
