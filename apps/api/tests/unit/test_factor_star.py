"""因子模板星标：PATCH 写入、响应返回，模板同步不改写。"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

from quant_etf_api.api.routers.factors import update_factor
from quant_etf_api.factors.catalog import build_default_registry
from quant_etf_api.infra.db.models.core import FactorDefinitionModel
from quant_etf_api.schemas.factor import FactorUpdateRequest
from quant_etf_api.services.factor_admin_service import FactorAdminService

_REGISTRY = build_default_registry()


def _row(factor_id: str, **overrides: Any) -> FactorDefinitionModel:
    """构造一条 factor_definition 行（未落库）。"""
    fields: dict[str, Any] = {
        "factor_id": factor_id,
        "name": factor_id,
        "category": None,
        "version": "0.0.0",
        "description": "",
        "required_data": [],
        "is_active": True,
        "is_starred": False,
        "value_shape": "asset",
        "usage": [],
        "parameter_schema": {},
        "default_params": {},
    }
    fields.update(overrides)
    return FactorDefinitionModel(**fields)


class TestFactorStar:
    """因子星标读写。"""

    def test_patch_toggles_star_and_response_exposes_it(self, monkeypatch: Any) -> None:
        """PATCH 只传 is_starred 时写入星标并在响应中返回，其他字段不变。"""
        row = _row("macd", name="MACD 趋势振荡")
        repo = MagicMock()
        repo.find_by_id.return_value = row
        monkeypatch.setattr(
            "quant_etf_api.api.routers.factors.FactorDefinitionRepository",
            lambda db: repo,
        )
        db = MagicMock()

        resp = update_factor("macd", FactorUpdateRequest(is_starred=True), db, _REGISTRY)
        assert resp.is_starred is True
        assert row.is_starred is True
        assert row.name == "MACD 趋势振荡"
        db.commit.assert_called_once()

        resp = update_factor("macd", FactorUpdateRequest(is_starred=False), db, _REGISTRY)
        assert resp.is_starred is False

    def test_sync_keeps_existing_star(self) -> None:
        """模板同步更新代码管控字段时不改写用户设置的星标。"""
        template_id = _REGISTRY.all()[0].template_id
        row = _row(template_id, is_starred=True)
        db = MagicMock()
        svc = FactorAdminService(db, _REGISTRY)
        svc._repo = MagicMock()
        svc._repo.find_all.return_value = [row]

        stats = svc.sync_factor_definitions()
        assert stats["updated"] == 1
        assert row.is_starred is True
