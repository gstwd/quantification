"""个股日频表 (stock_code, trade_date) 索引改为覆盖成分面板读取列的覆盖索引。

成分扩散与成分聚合因子按 (个股集合, 日期区间) 读取少数几列：普通索引只能定位行，
仍要回表随机读取 2–3 GB 的宽表堆页面。索引 INCLUDE 这些列后可走 index-only scan。
覆盖索引的键列与原 ``ix_*_code_date`` 相同，原有按股票查询照常使用，故替换而非并存。

- stock_daily_close：INCLUDE close（成分扩散收盘面板）；
- stock_daily_basic：INCLUDE 换手率 / 自由流通换手率 / PE TTM / PB / 股息率 TTM；
- stock_moneyflow：INCLUDE 小 / 中 / 大 / 特大单买入额与大 / 特大单卖出额。

INCLUDE 列须与 ``factors/builtins/constituent.STOCK_PANEL_FIELDS`` 一致
（``test_stock_panel_covering_indexes`` 守护）。在线建索引使用 CONCURRENTLY，不阻塞写入；
建索引中途失败会留下 INVALID 索引，须先手动删除再重跑。

Revision ID: 0072_stock_panel_covering_indexes
Revises: 0071_factor_definition_starred
Create Date: 2026-12-02
"""

from __future__ import annotations

from alembic import op

revision = "0072_stock_panel_covering_indexes"
down_revision = "0071_factor_definition_starred"
branch_labels = None
depends_on = None

# 表 → INCLUDE 列
_COVERING: dict[str, tuple[str, ...]] = {
    "stock_daily_close": ("close",),
    "stock_daily_basic": ("turnover_rate", "turnover_rate_f", "pe_ttm", "pb", "dv_ttm"),
    "stock_moneyflow": (
        "buy_sm_amount",
        "buy_md_amount",
        "buy_lg_amount",
        "buy_elg_amount",
        "sell_lg_amount",
        "sell_elg_amount",
    ),
}


def upgrade() -> None:
    """建覆盖索引后删除同键列的普通索引。"""
    with op.get_context().autocommit_block():
        for table, include in _COVERING.items():
            op.create_index(
                f"ix_{table}_code_date_cover",
                table,
                ["stock_code", "trade_date"],
                postgresql_include=list(include),
                postgresql_concurrently=True,
            )
            op.drop_index(
                f"ix_{table}_code_date",
                table_name=table,
                postgresql_concurrently=True,
            )


def downgrade() -> None:
    """恢复普通 (stock_code, trade_date) 索引并删除覆盖索引。"""
    with op.get_context().autocommit_block():
        for table in _COVERING:
            op.create_index(
                f"ix_{table}_code_date",
                table,
                ["stock_code", "trade_date"],
                postgresql_concurrently=True,
            )
            op.drop_index(
                f"ix_{table}_code_date_cover",
                table_name=table,
                postgresql_concurrently=True,
            )
