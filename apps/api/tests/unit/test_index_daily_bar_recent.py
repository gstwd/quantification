"""指数列表汇总数据的单元测试。

覆盖 K 线小图依赖的 IndexDailyBarRepository.find_recent_by_codes（一次取回
每个指数各自最近 N 条日线），以及日线健康摘要的快照转换。
"""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from quant_etf_api.infra.db.models.core import IndexDailyBarModel
from quant_etf_api.infra.db.repositories.index_daily_bar import IndexDailyBarRepository


def _seed(session: Session) -> None:
    """写入两个指数的日线：000300 共 25 天，000905 共 3 天。"""
    row_id = 1
    for code, days in (("000300", 25), ("000905", 3)):
        for i in range(days):
            close = 100.0 + i
            session.add(
                IndexDailyBarModel(
                    id=row_id,
                    trade_date=date(2026, 1, 1) + timedelta(days=i),
                    index_code=code,
                    open_price=close - 0.5,
                    high_price=close + 1.0,
                    low_price=close - 1.0,
                    close_price=close,
                    change_pct=0.1,
                    source="tushare",
                )
            )
            row_id += 1
    session.commit()


def test_find_recent_by_codes_limits_each_index_and_sorts_ascending() -> None:
    """每个指数各取最近 N 条、按交易日升序；数据不足 N 条时全部返回。"""
    engine = create_engine("sqlite://")
    IndexDailyBarModel.__table__.create(engine)
    with Session(engine) as session:
        _seed(session)
        result = IndexDailyBarRepository(session).find_recent_by_codes(
            ["000300", "000905", "399006"], 20
        )

    assert set(result) == {"000300", "000905"}
    hs300 = result["000300"]
    assert len(hs300) == 20
    assert hs300[0].trade_date == date(2026, 1, 6)
    assert hs300[-1].trade_date == date(2026, 1, 25)
    assert [b.trade_date for b in hs300] == sorted(b.trade_date for b in hs300)
    assert len(result["000905"]) == 3


def test_find_recent_by_codes_empty_input() -> None:
    """空代码列表或非正 limit 直接返回空映射。"""
    engine = create_engine("sqlite://")
    IndexDailyBarModel.__table__.create(engine)
    with Session(engine) as session:
        repo = IndexDailyBarRepository(session)
        assert repo.find_recent_by_codes([], 20) == {}
        assert repo.find_recent_by_codes(["000300"], 0) == {}


def test_to_bar_health_maps_snapshot_fields() -> None:
    """指数列表的日线健康摘要原样取自 data_health_snapshot，无快照时为 None。"""
    from datetime import datetime

    from quant_etf_api.infra.db.models.core import DataHealthSnapshotModel
    from quant_etf_api.services.ingest_service import to_health_summary

    assert to_health_summary(None) is None
    row = DataHealthSnapshotModel(
        dataset_key="index_daily_bar",
        partition_key="000300",
        health_status="warning",
        earliest_date=date(2005, 1, 4),
        latest_date=date(2026, 12, 1),
        record_count=5300,
        missing_count=2,
        invalid_count=1,
        last_checked_at=datetime(2026, 12, 2, 4, 0),
    )
    health = to_health_summary(row)
    assert health is not None
    assert health.health_status == "warning"
    assert (health.earliest_date, health.latest_date) == (date(2005, 1, 4), date(2026, 12, 1))
    assert (health.missing_count, health.invalid_count) == (2, 1)
    assert health.last_checked_at is not None and health.last_checked_at.tzinfo is not None
