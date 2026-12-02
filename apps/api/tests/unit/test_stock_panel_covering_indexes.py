"""个股日频表覆盖索引与成分面板读取列一致性测试。

覆盖索引 INCLUDE 列少于面板实际读取的列时查询仍然正确，只是静默退回回表读取；
本测试在面板字段或索引声明单独变化时提醒同步（同时同步迁移）。
"""

from __future__ import annotations

import pytest
from sqlalchemy import Index, Table

from quant_etf_api.factors.builtins.constituent import STOCK_PANEL_FIELDS
from quant_etf_api.infra.db.models.industry import StockDailyCloseModel
from quant_etf_api.infra.db.models.stock import StockDailyBasicModel, StockMoneyflowModel


def _covering_index(table: Table) -> Index:
    """返回表上的 (stock_code, trade_date) 覆盖索引。"""
    matches = [index for index in table.indexes if index.name.endswith("_code_date_cover")]
    assert len(matches) == 1, f"{table.name} 应有且只有一个覆盖索引"
    return matches[0]


@pytest.mark.parametrize(
    ("table", "expected"),
    [
        (StockDailyBasicModel.__table__, STOCK_PANEL_FIELDS["stock_daily_basic"]),
        (StockMoneyflowModel.__table__, STOCK_PANEL_FIELDS["stock_moneyflow"]),
        # 成分扩散的收盘面板只读 close
        (StockDailyCloseModel.__table__, ("close",)),
    ],
)
def test_covering_index_includes_panel_columns(table: Table, expected: tuple[str, ...]) -> None:
    """覆盖索引键列为 (stock_code, trade_date)，INCLUDE 列与面板读取列一致。"""
    index = _covering_index(table)
    assert [column.name for column in index.columns] == ["stock_code", "trade_date"]
    assert sorted(index.dialect_options["postgresql"]["include"]) == sorted(expected)
