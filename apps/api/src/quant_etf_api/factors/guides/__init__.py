"""因子说明书汇总：模板 ID → FactorGuide。

各类别说明书分文件维护，此处合并为只读字典。新增因子模板时必须在对应类别文件
补齐说明书，``tests/unit/test_factor_guides.py`` 强制校验覆盖与参数键一致性。
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from quant_etf_api.factors.guides.base import FactorGuide, ParameterGuide
from quant_etf_api.factors.guides.composite import GUIDES as _COMPOSITE
from quant_etf_api.factors.guides.macro_market import GUIDES as _MACRO_MARKET
from quant_etf_api.factors.guides.momentum import GUIDES as _MOMENTUM
from quant_etf_api.factors.guides.structure import GUIDES as _STRUCTURE
from quant_etf_api.factors.guides.trend import GUIDES as _TREND
from quant_etf_api.factors.guides.valuation import GUIDES as _VALUATION
from quant_etf_api.factors.guides.volatility import GUIDES as _VOLATILITY
from quant_etf_api.factors.guides.volume_flow import GUIDES as _VOLUME_FLOW


def _merge(*groups: Mapping[str, FactorGuide]) -> Mapping[str, FactorGuide]:
    """合并各类别说明书，模板 ID 重复时报错。"""
    merged: dict[str, FactorGuide] = {}
    for group in groups:
        for template_id, guide in group.items():
            if template_id in merged:
                raise ValueError(f"因子说明书重复登记：{template_id}")
            merged[template_id] = guide
    return MappingProxyType(merged)


FACTOR_GUIDES: Mapping[str, FactorGuide] = _merge(
    _TREND,
    _MOMENTUM,
    _VOLATILITY,
    _VOLUME_FLOW,
    _VALUATION,
    _MACRO_MARKET,
    _STRUCTURE,
    _COMPOSITE,
)


def get_factor_guide(template_id: str) -> FactorGuide | None:
    """返回模板说明书。

    Args:
        template_id: 因子模板 ID。

    Returns:
        说明书；未登记时为 None。
    """
    return FACTOR_GUIDES.get(template_id)


__all__ = ["FACTOR_GUIDES", "FactorGuide", "ParameterGuide", "get_factor_guide"]
