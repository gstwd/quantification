"""因子说明书覆盖与一致性测试。

说明书跟随模板代码维护：每个注册模板必须有说明书，参数说明的键必须与模板
parameter_schema 完全一致，各分区不得为空，且通过因子模板接口返回。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from quant_etf_api.factors.catalog import build_default_registry
from quant_etf_api.factors.guides import FACTOR_GUIDES, get_factor_guide

_REGISTRY = build_default_registry()
_TEMPLATE_IDS = [template.template_id for template in _REGISTRY.all()]


def test_every_template_has_guide() -> None:
    """每个注册模板都有说明书，说明书也不引用已不存在的模板。"""
    missing = sorted(set(_TEMPLATE_IDS) - set(FACTOR_GUIDES))
    orphan = sorted(set(FACTOR_GUIDES) - set(_TEMPLATE_IDS))
    assert missing == [], f"缺少说明书：{missing}"
    assert orphan == [], f"说明书对应的模板不存在：{orphan}"


@pytest.mark.parametrize("template_id", _TEMPLATE_IDS)
def test_guide_parameters_match_schema(template_id: str) -> None:
    """参数说明的键集合与模板 parameter_schema 一致（零参数模板为空）。"""
    template = _REGISTRY.get(template_id)
    guide = get_factor_guide(template_id)
    assert template is not None and guide is not None
    assert set(guide.parameters) == set(template.parameter_schema)
    for key, spec in guide.parameters.items():
        assert spec.meaning.strip(), f"{template_id}.{key} 缺少参数含义"
        assert spec.tuning.strip(), f"{template_id}.{key} 缺少调整依据"


@pytest.mark.parametrize("template_id", _TEMPLATE_IDS)
def test_guide_sections_not_empty(template_id: str) -> None:
    """定义、口径、用法、读图、场景、弊端各分区都有内容。"""
    guide = get_factor_guide(template_id)
    assert guide is not None
    assert guide.summary.strip()
    assert guide.formula.strip()
    for section in ("usage", "chart_reading", "scenarios", "drawbacks"):
        lines = getattr(guide, section)
        assert lines, f"{template_id}.{section} 为空"
        assert all(line.strip() for line in lines), f"{template_id}.{section} 含空行"


def test_spec_response_exposes_guide() -> None:
    """因子模板接口返回说明书，已移除模板为 None。"""
    from quant_etf_api.api.routers.factors import _spec_response

    row = SimpleNamespace(
        factor_id="macd",
        name="MACD 趋势振荡",
        category="technical",
        version="1.0.0",
        description="",
        required_data=["index_bars"],
        is_active=True,
        is_starred=False,
        value_shape="asset",
        usage=["timing", "filter"],
        parameter_schema={},
        default_params={},
    )
    response = _spec_response(row, _REGISTRY)
    assert response.guide is not None
    assert set(response.guide.parameters) == {
        "fast_period",
        "slow_period",
        "signal_period",
        "output",
    }
    assert response.guide.drawbacks
    ghost = SimpleNamespace(**{**row.__dict__, "factor_id": "removed_template"})
    assert _spec_response(ghost, _REGISTRY).guide is None
