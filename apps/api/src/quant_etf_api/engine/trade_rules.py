"""进出场阶段：按资产的持有状态应用入场 / 离场规则（过滤之后、排名之前）。

本阶段无状态：持有集合取自 ``EngineContext.current_holdings``（回测为主循环的调仓前
实际持仓，实时由状态回放重建），与排名缓冲带同一来源。

- 持有中的资产：满足离场规则 → 离场；否则保留（不再要求入场条件成立）。
- 未持有的资产：满足入场规则 → 入场候选；否则出局。
- 未通过评分或硬过滤（不在输入得分里）的持有资产同样离场。

规则口径与过滤一致：比较因子原值，缺失按规则的 ``missing_strategy`` 处理
（pass=视为满足，fail/exclude=视为不满足）。ATR 止损依赖入场价与入场 ATR，
属于路径状态，由风控叠加层处理，不在本阶段。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from quant_etf_api.engine.base import EngineContext
from quant_etf_api.engine.config import TradeRulesConfig
from quant_etf_api.engine.filter import evaluate_rule_group


@dataclass(frozen=True)
class TradeRulesOutcome:
    """进出场阶段结果。

    Attributes:
        scores: 保留资产与入场候选的得分（交给排名）。
        held: 调仓前持有的资产。
        kept: 继续持有的资产（排名时优先占位）。
        candidates: 满足入场规则的未持有资产。
        exited: 离场的持有资产（满足离场规则，或未通过评分 / 硬过滤）。
    """

    scores: dict[str, float]
    held: frozenset[str] = field(default_factory=frozenset)
    kept: frozenset[str] = field(default_factory=frozenset)
    candidates: frozenset[str] = field(default_factory=frozenset)
    exited: frozenset[str] = field(default_factory=frozenset)


def held_assets(holdings: dict[str, float] | None) -> frozenset[str]:
    """调仓前持有的资产（权重 > 0）。

    Args:
        holdings: 调仓前实际持仓；None 表示无持仓信息。

    Returns:
        持有资产集合。
    """
    return frozenset(code for code, weight in (holdings or {}).items() if weight > 0)


def apply_trade_rules(
    config: TradeRulesConfig,
    scores: dict[str, float],
    context: EngineContext,
) -> TradeRulesOutcome:
    """对过滤后的资产应用进出场规则。

    Args:
        config: 进出场规则。
        scores: 过滤后的资产得分。
        context: 引擎上下文（持有状态取 ``current_holdings``）。

    Returns:
        TradeRulesOutcome。
    """
    held = held_assets(context.current_holdings)
    kept: set[str] = set()
    candidates: set[str] = set()
    exited: set[str] = set(held - set(scores))
    for code in scores:

        def lookup(ref: str, _code: str = code) -> float | None:
            return context.asset_factors.get((_code, ref))

        if code in held:
            if config.exit is not None and evaluate_rule_group(
                config.exit, lookup, short_circuit=True
            ):
                exited.add(code)
            else:
                kept.add(code)
        elif evaluate_rule_group(config.entry, lookup, short_circuit=True):
            candidates.add(code)
    chosen = kept | candidates
    return TradeRulesOutcome(
        scores={code: score for code, score in scores.items() if code in chosen},
        held=held,
        kept=frozenset(kept),
        candidates=frozenset(candidates),
        exited=frozenset(exited),
    )
