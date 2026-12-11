"""仓位等比缩放与双腿持仓合成（纯领域逻辑）。

风险腿的语义是"只动仓位、不动成分"：保持现有成分与相对权重不变，把组合总
仓位缩放到择时给出的目标暴露。本模块提供该操作的唯一实现，供回测主循环与
实时摘要共用，避免两侧各写一份产生口径分叉。

舍入口径与 ``engine/risk.py`` 的历史实现一致（逐资产 4 位小数），但额外做
"总量不超目标"的和差校正：逐腿四舍五入会带来 n×5e-5 量级的误差，若不校正，
反复缩放会让实际暴露缓慢漂移并可能越过 ``max_portfolio_exposure`` /
``min_cash_ratio`` 约束。
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# 和差校正容差：小于该值的偏差视为四舍五入噪声，不再从某个资产上扣减
_EXPOSURE_EPSILON = 1e-9


def scale_to_exposure(
    positions: dict[str, float],
    target_exposure: float,
    max_asset_weight: float | None = None,
) -> dict[str, float]:
    """保持成分与相对权重，把总仓位等比缩放到目标暴露。

    Args:
        positions: 现有持仓权重，key=index_code，value=权重（非正权重被丢弃）。
        target_exposure: 目标总仓位（0-1）。<=0 表示清仓。
        max_asset_weight: 单资产仓位上限，None 表示不限制。缩放放大仓位时可能
            越过风控上限，超出部分留作现金（与引擎风控"裁剪不再分配"的口径一致）。

    Returns:
        缩放后的持仓权重（4 位小数，非正权重已剔除）。

    Notes:
        目标暴露为 0 时返回空字典（清仓）；空持仓不建仓（风险腿不选股）。
        逐腿四舍五入后若总量超过目标，从最大的一腿扣回差额，保证实际暴露
        **不超过**目标仓位。
    """
    # 1. 剔除非正权重：占比为零的资产不应占据仓位键位
    held = {code: weight for code, weight in positions.items() if weight > 0}
    if not held:
        return {}
    if target_exposure <= 0:
        return {}

    current_exposure = sum(held.values())
    factor = target_exposure / current_exposure
    scaled = {code: round(weight * factor, 4) for code, weight in held.items()}

    # 2. 和差校正：逐腿取整可能让总量越过目标仓位（风控上限），从最大腿扣回。
    #    反复缩放时舍入噪声不能累积，因此逐次扣减直到回到目标以内（通常 1 次）。
    for _ in range(len(scaled)):
        excess = round(sum(scaled.values()) - target_exposure, 10)
        if excess <= _EXPOSURE_EPSILON:
            break
        largest = max(scaled, key=lambda code: scaled[code])
        scaled[largest] = round(max(0.0, scaled[largest] - excess), 4)

    # 3. 单资产上限裁剪：只换成分维持旧仓位、或风险腿把仓位放大时，单个资产
    #    可能越过风控上限；超出部分不再分配给其他资产，留作现金
    if max_asset_weight is not None:
        scaled = {code: min(weight, max_asset_weight) for code, weight in scaled.items()}

    # 4. 校正后可能产生 0 权重，顺带清理，避免落库出现 0 持仓
    return {code: weight for code, weight in scaled.items() if weight > 0}


def compose_signal_positions(
    *,
    previous: dict[str, float],
    chosen: set[str],
    selection_target: dict[str, float],
    timing_target_exposure: float,
    should_scale_risk: bool,
    max_asset_weight: float | None = None,
) -> dict[str, float]:
    """进出场规则下、选股腿未到期时的当日目标：只交易进出场变化的资产。

    合成口径：

    1. 离场资产（持有但不在当日入选集合里）权重归 0，转为现金；
    2. 保留资产沿用漂移后的实际权重，不做再平衡；
    3. 入场资产取引擎目标权重（权重为 0 的不入场，例如择时目标仓位为 0）；
       "保留 + 入场"超过择时目标总仓位时，等比压缩保留资产为入场腾出额度；
    4. 风险腿同日到期时，再把结果整体缩放到择时目标总仓位。

    入选集合没有变化、风险腿也未到期时结果等于现有持仓。

    Args:
        previous: 调仓前的实际持仓权重。
        chosen: 引擎当日入选的资产（排名截取后的集合，含继续持有的资产）。
        selection_target: 引擎当日目标持仓权重。
        timing_target_exposure: 择时目标总仓位（已过组合级风控上限）。
        should_scale_risk: 风险腿当日是否到期。
        max_asset_weight: 生效风控的单资产上限，None 表示未配置风控。

    Returns:
        合成后的当日目标持仓权重。
    """
    held = {code: weight for code, weight in previous.items() if weight > 0}
    kept = {code: weight for code, weight in held.items() if code in chosen}
    entered = {
        code: weight
        for code, weight in selection_target.items()
        if code not in held and code in chosen and weight > 0
    }
    if entered:
        room = max(timing_target_exposure - sum(entered.values()), 0.0)
        if kept and sum(kept.values()) > room + _EXPOSURE_EPSILON:
            # 新入场按目标权重建仓，额度不足时从保留资产等比腾出
            kept = scale_to_exposure(kept, room)
    positions = {**kept, **entered}
    if should_scale_risk:
        return scale_to_exposure(positions, timing_target_exposure, max_asset_weight)
    return positions


def compose_two_leg_positions(
    *,
    previous: dict[str, float],
    selection_target: dict[str, float],
    timing_target_exposure: float,
    should_select: bool,
    should_scale_risk: bool,
    max_asset_weight: float | None = None,
) -> dict[str, float]:
    """按"选股腿换成分、风险腿缩仓位"合成当日目标持仓。

    合成口径（回测与实时共用）：

    1. **两腿同日到期**（含两腿同频，即平铺写法的存量配置）：直接采用引擎当日给出的
       "新成分 + 择时目标仓位"，即单腿口径：择时目标仓位控制总仓位、引擎输出的
       成分作为持仓。
    2. **仅选股腿到期**：换成新成分，并把总量缩放到调仓前的实际总仓位
       （只换成分、不调整暴露）。
    3. **仅风险腿到期**：保持现有成分与相对权重，等比缩放到择时目标总仓位；
       现有仓位为空时不建仓（风险腿不负责选股）。择时目标仓位只由 regime 与
       组合级风控决定——当日过滤后无入选资产、或入选资产被单资产上限裁剪，都
       不应让风险腿清仓或压低现有组合的仓位。
    4. **两腿都不到期**：维持现有持仓。

    情形 2、3 缩放后都按单资产上限裁剪（超出部分留作现金）。

    Args:
        previous: 调仓前的实际持仓权重。
        selection_target: 引擎当日给出的目标持仓权重（已含择时目标仓位）。
        timing_target_exposure: 择时目标总仓位（引擎 ``EngineResult.timing_target_exposure``，
            已过组合级风控上限，与当日选股结果无关）。
        should_select: 选股腿当日是否到期。
        should_scale_risk: 风险腿当日是否到期。
        max_asset_weight: 生效风控的单资产上限，None 表示未配置风控。

    Returns:
        合成后的当日目标持仓权重。
    """
    if should_select:
        if not selection_target:
            # 引擎当日无入选资产：整仓清空（不会"缩放到原有仓位"）
            return {}
        if should_scale_risk:
            # 两腿同日：引擎权重即"新成分 + 择时目标仓位"
            return dict(selection_target)
        previous_exposure = sum(previous.values())
        if previous_exposure <= 0:
            # 首次建仓：没有"当前总仓位"可维持，直接使用引擎的择时目标仓位
            logger.debug("选股腿首次建仓，直接采用引擎目标仓位")
            return dict(selection_target)
        # 只换成分、不调整暴露：把新成分缩放到调仓前的实际总仓位
        return scale_to_exposure(selection_target, previous_exposure, max_asset_weight)
    if should_scale_risk:
        # 风险腿只动仓位：现有成分为空时不建仓
        return scale_to_exposure(previous, timing_target_exposure, max_asset_weight)
    return dict(previous)
