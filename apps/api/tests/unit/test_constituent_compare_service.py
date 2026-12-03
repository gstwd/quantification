"""指数成分对比服务与路由边界测试（仓库用替身，不连数据库）。"""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from quant_etf_api.api.routers import market_data as router_module
from quant_etf_api.services import constituent_compare_service as module
from quant_etf_api.services.constituent_compare_service import (
    ConstituentCompareService,
    ConstituentTargetNotFound,
)

AS_OF = date(2026, 12, 3)

# (index_code, stock_code, weight, start_date, snapshot_type)
_INDEX_ROWS: dict[str, list[tuple[str, str, float | None, date, str]]] = {
    "000300": [
        ("000300", "600000", 0.6, date(2026, 12, 2), "current_snapshot"),
        ("000300", "600000", 0.5, date(2026, 12, 2), "pit"),
        ("000300", "000001", 0.4, date(2026, 12, 2), "current_snapshot"),
    ],
    "000905": [
        ("000905", "000001", None, date(2026, 8, 31), "pit"),
        ("000905", "300001", None, date(2026, 8, 31), "pit"),
    ],
    "000852": [],
}
_MEMBERSHIP = {
    "600000": "801780",
    "000001": "801780",
    "601111": "801780",
    "688888": "801780",
    "300001": "801080",
}
_DELISTED = {"601111"}
_CIRC_MV = {"600000": (date(2026, 12, 2), 300.0), "000001": (date(2026, 12, 1), 100.0)}


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> ConstituentCompareService:
    """装配使用内存替身仓库的服务。"""

    class FakeBenchmarkRepo:
        def __init__(self, _db: Any) -> None: ...

        def find_by_code(self, code: str) -> Any:
            return SimpleNamespace(name_cn=f"指数{code}") if code in _INDEX_ROWS else None

    class FakeMemberRepo:
        def __init__(self, _db: Any) -> None: ...

        def find_panel_rows(self, codes: list[str], start: date, end: date) -> list[Any]:
            return [row for code in codes for row in _INDEX_ROWS[code] if row[3] <= end]

    class FakeMembershipRepo:
        def __init__(self, _db: Any) -> None: ...

        def current_membership_map(self, _end: date) -> dict[str, str]:
            return dict(_MEMBERSHIP)

    class FakeIndustryUniverseRepo:
        def __init__(self, _db: Any) -> None: ...

        def find_all(self) -> list[Any]:
            return [SimpleNamespace(industry_code="801780.SI", name_cn="银行")]

    class FakeStockRepo:
        def __init__(self, _db: Any) -> None: ...

        def find_delisted_codes(self, _as_of: date) -> set[str]:
            return set(_DELISTED)

        def find_all(self, codes: list[str] | None = None) -> list[Any]:
            return [SimpleNamespace(stock_code=c, name_cn=f"股{c}") for c in codes or []]

    class FakeDailyBasicRepo:
        def __init__(self, _db: Any) -> None: ...

        def latest_circ_mv(self, codes: list[str], _as_of: date, lookback_days: int = 30) -> Any:
            return {code: _CIRC_MV[code] for code in codes if code in _CIRC_MV}

    monkeypatch.setattr(module, "BenchmarkIndexRepository", FakeBenchmarkRepo)
    monkeypatch.setattr(module, "IndexMemberEventRepository", FakeMemberRepo)
    monkeypatch.setattr(module, "IndustryMembershipEventRepository", FakeMembershipRepo)
    monkeypatch.setattr(module, "IndustryUniverseRepository", FakeIndustryUniverseRepo)
    monkeypatch.setattr(module, "StockUniverseRepository", FakeStockRepo)
    monkeypatch.setattr(module, "StockDailyBasicRepository", FakeDailyBasicRepo)
    return ConstituentCompareService(MagicMock())


def test_compare_with_industry_dedupes_and_filters(service: ConstituentCompareService) -> None:
    """指数成分按股票去重（快照优先），行业剔除退市股、缺市值股计入未加权。"""
    result = service.compare("000300", "industry", "801780", AS_OF)
    assert result.left.member_count == 2
    assert result.left.weight_basis == "index_weight"
    assert result.right.name == "银行"
    assert result.right.member_count == 3  # 601111 已退市被剔除
    assert result.right.weight_basis == "circ_mv"
    assert result.right.unweighted_count == 1  # 688888 无流通市值
    assert result.right.effective_date == date(2026, 12, 2)
    assert result.stats is not None
    assert result.stats.intersection_count == 2
    assert result.stats.right_only_count == 1
    assert result.stats.left_coverage == pytest.approx(1.0)
    assert result.stats.right_weight_in_common == pytest.approx(1.0)
    top = result.rows[0]
    assert top.stock_code == "600000"
    assert top.left_weight == pytest.approx(0.6)
    assert top.right_weight == pytest.approx(0.75)
    assert top.industry_name == "银行"


def test_compare_with_index_equal_weight(service: ConstituentCompareService) -> None:
    """另一指数无权重时按等权，分组标注正确。"""
    result = service.compare("000300", "index", "000905", AS_OF)
    assert result.right.weight_basis == "equal"
    groups = {row.stock_code: row.group for row in result.rows}
    assert groups == {"600000": "left_only", "000001": "both", "300001": "right_only"}
    assert result.stats is not None
    assert result.stats.weighted_overlap == pytest.approx(0.4)


def test_compare_before_snapshot_is_unavailable(service: ConstituentCompareService) -> None:
    """日期早于成分事件时该侧无数据，不回填，指标为空。"""
    result = service.compare("000300", "index", "000852", AS_OF)
    assert result.right.available is False
    assert result.right.message
    assert result.stats is None


def test_compare_self_and_unknown(service: ConstituentCompareService) -> None:
    """对比自身报 ValueError，不存在的指数或行业报未找到。"""
    with pytest.raises(ValueError):
        service.compare("000300", "index", "000300", AS_OF)
    with pytest.raises(ConstituentTargetNotFound):
        service.compare("999999", "industry", "801780", AS_OF)
    with pytest.raises(ConstituentTargetNotFound):
        service.compare("000300", "industry", "809999", AS_OF)


def test_industry_exposure(service: ConstituentCompareService) -> None:
    """行业构成：权重合计为 1，覆盖率按行业剔除退市后的成分数。"""
    result = service.industry_exposure("000300", AS_OF)
    assert len(result.items) == 1
    item = result.items[0]
    assert item.industry_name == "银行"
    assert item.weight == pytest.approx(1.0)
    assert item.member_count == 2
    assert item.industry_member_count == 3
    assert item.industry_coverage == pytest.approx(2 / 3)


def test_router_maps_errors(
    service: ConstituentCompareService, monkeypatch: pytest.MonkeyPatch
) -> None:
    """路由把对比自身映射为 422，把不存在映射为 404。"""
    monkeypatch.setattr(router_module, "ConstituentCompareService", lambda _db: service)
    with pytest.raises(HTTPException) as self_exc:
        router_module.index_constituent_compare(
            "000300", target_type="index", target_code="000300", as_of=AS_OF, db=MagicMock()
        )
    assert self_exc.value.status_code == 422
    with pytest.raises(HTTPException) as missing_exc:
        router_module.index_industry_exposure("999999", as_of=AS_OF, db=MagicMock())
    assert missing_exc.value.status_code == 404
