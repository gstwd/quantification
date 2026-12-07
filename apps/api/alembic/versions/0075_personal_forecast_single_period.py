"""个人预测收敛为单周期情景路径：清空存量预测，删除四周期遗留列，周期键限定为一个月。

个人预测只发布 ``market_forecast_v2`` 未来一个月情景路径预测。本迁移：

1. 删除全部预测运行（外键级联删除周期、判断链事件与结算），之后按当前契约重新生成；
2. 删除 ``market_forecast_horizon.base_probability_pct``（与最终方向概率恒等）与
   ``market_forecast_outcome.range_hit``（情景路径预测没有预期收益区间）；
3. 为 ``market_forecast_horizon.horizon_key`` 增加只允许 ``next_month`` 的检查约束。

downgrade 删除约束并加回两列（带缺省值）；已删除的预测数据不可恢复。

Revision ID: 0075_personal_forecast_single_period
Revises: 0074_drop_market_experience
Create Date: 2026-12-07
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0075_personal_forecast_single_period"
down_revision = "0074_drop_market_experience"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """清空预测、删除遗留列并限定周期键。"""
    op.execute("DELETE FROM market_forecast_run")
    op.drop_column("market_forecast_horizon", "base_probability_pct")
    op.drop_column("market_forecast_outcome", "range_hit")
    op.create_check_constraint(
        "ck_market_forecast_horizon_key",
        "market_forecast_horizon",
        "horizon_key = 'next_month'",
    )


def downgrade() -> None:
    """删除约束并加回两列；已删除的数据不恢复。"""
    op.drop_constraint("ck_market_forecast_horizon_key", "market_forecast_horizon", type_="check")
    op.add_column(
        "market_forecast_outcome",
        sa.Column("range_hit", sa.Boolean(), nullable=True, comment="区间是否命中"),
    )
    op.add_column(
        "market_forecast_horizon",
        sa.Column(
            "base_probability_pct",
            sa.Float(),
            nullable=False,
            server_default="0",
            comment="技术基础方向概率",
        ),
    )
