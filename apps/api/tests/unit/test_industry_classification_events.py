"""申万分类历史解析测试：不按更新日期丢弃仍有效的旧行，旧编码段不被错误延续。"""

from __future__ import annotations

from datetime import date

from quant_etf_api.domain.industry.constants import (
    SW_CLASSIFICATION_EPOCH,
    SW_CLASSIFICATION_PREFIX_TO_L1,
)
from quant_etf_api.domain.industry.membership import (
    current_membership_map,
    resolve_classification_events,
)

EPOCH = SW_CLASSIFICATION_EPOCH


def _resolve(rows: list[tuple[str, date, str]]) -> tuple[list[tuple[str, str, date]], int]:
    """用现行前缀映射与切换日解析。"""
    return resolve_classification_events(
        rows, prefix_to_l1=SW_CLASSIFICATION_PREFIX_TO_L1, epoch=EPOCH
    )


def test_unchanged_pre_epoch_row_is_kept_from_epoch() -> None:
    """分类未变、只有切换日前一行的股票（如美的 330102）从切换日起归属家电。"""
    events, skipped = _resolve([("000333", date(2013, 1, 18), "330102")])
    assert events == [("000333", "801110", EPOCH)]
    assert skipped == 0


def test_valid_old_row_after_epoch_is_kept() -> None:
    """切换日后、未经 2021 回写的有效行照常采纳。"""
    events, _ = _resolve(
        [
            ("000100", date(2007, 7, 2), "330201"),
            ("000100", date(2019, 4, 22), "270301"),
        ]
    )
    assert events == [
        ("000100", "801110", EPOCH),
        ("000100", "801080", date(2019, 4, 22)),
    ]


def test_rows_before_last_unmapped_row_are_dropped() -> None:
    """最后一条无法映射的旧编码行之前的行不采纳，避免更早的行业被错误延续。"""
    events, skipped = _resolve(
        [
            ("600001", date(2010, 1, 1), "270101"),  # 电子（之后被旧编码段打断）
            ("600001", date(2015, 1, 1), "260101"),  # 旧体系编码，无法映射
            ("600001", date(2021, 7, 30), "630101"),  # 2021 版回写
        ]
    )
    assert events == [("600001", "801730", date(2021, 7, 30))]
    assert skipped == 2
    asof_2018 = current_membership_map([(s, i, d) for s, i, d in events], end_date=date(2018, 1, 1))
    assert asof_2018 == {}


def test_trailing_unmapped_row_drops_stock() -> None:
    """最新一行无法映射时该股票不产生事件（不沿用过期行业）。"""
    events, skipped = _resolve(
        [
            ("600002", date(2016, 1, 1), "270101"),
            ("600002", date(2018, 1, 1), "260101"),
        ]
    )
    assert events == []
    assert skipped == 2


def test_multiple_pre_epoch_rows_collapse_to_latest() -> None:
    """多条切换日前的行折叠到切换日时，只保留时间线上最后一条。"""
    events, skipped = _resolve(
        [
            ("600003", date(2005, 1, 1), "370101"),
            ("600003", date(2012, 1, 1), "220101"),
            ("600003", date(2020, 1, 1), "220201"),
        ]
    )
    assert events == [
        ("600003", "801030", EPOCH),
        ("600003", "801030", date(2020, 1, 1)),
    ]
    assert skipped == 1


def test_input_order_irrelevant_across_stocks() -> None:
    """不同股票交错输入，按股票与生效日升序输出。"""
    events, _ = _resolve(
        [
            ("600005", date(2022, 1, 1), "480101"),
            ("600004", date(2016, 1, 1), "490101"),
            ("600005", date(2016, 1, 1), "490101"),
        ]
    )
    assert events == [
        ("600004", "801790", date(2016, 1, 1)),
        ("600005", "801790", date(2016, 1, 1)),
        ("600005", "801780", date(2022, 1, 1)),
    ]
