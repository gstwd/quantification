"""指数级 RRG/扩散因子（消费行业面板与指数成分面板，输出每指数资产值）。

两个因子把申万行业与个股数据“吸收”为作用在每个指数资产上的普通因子：
- index_diffusion_ratio：指数成分股站上长期均线的占比（个股收盘 → 每指数扩散）；
- rrg_industry_match_score：内部先对行业面板做研报信号选择，再按指数
  成分股的申万行业暴露计算与选中行业集合的重合匹配分。

数据输入通过 FactorContext.panels 注入（由实时/回测两侧的因子数据
装配层按 required_data 组装），计算机本身保持纯函数，不直接访问 DB。
"""

from __future__ import annotations

import logging
import weakref
from datetime import date
from typing import Any

import numpy as np

from quant_etf_api.factors.base import (
    USAGE_FILTER,
    USAGE_RANK,
    USAGE_SCORE,
    FactorContext,
    FactorSpec,
    FactorValue,
)

logger = logging.getLogger(__name__)


def _default_diffusion_params() -> dict[str, Any]:
    """返回指数扩散默认参数（与扩散指标研究的 MA 口径一致）。"""
    return {
        "trend_window": 160,
        "fast_window": 150,
        "slow_window": 25,
        "weighting_mode": "index_weight",
    }


def _default_rrg_match_params() -> dict[str, Any]:
    """返回 RRG 行业匹配默认参数（与行业轮动研报复刻口径一致）。"""
    return {
        "lookback_ratio": 220,
        "lookback_mom": 60,
        "smooth_window": 20,
        "signal": "diffusion_rrg",
        "top_n": 6,
        "keep_quadrants": [1, 2],
        "benchmark_exclude": ["801230"],
        "diffusion_lookback": 220,
    }


_UNMAPPED_INDUSTRY = "__unmapped__"
_INDEX_DIFFUSION_CALCULATION_VERSION = "2026-09-index-diffusion-ma-v2"
_RRG_MATCH_CALCULATION_VERSION = "2026-09-rrg-diffusion-source-v2"


def _member_vector(
    members: list[dict[str, Any]],
    stock_index: dict[str, int],
    weighting_mode: str,
) -> tuple[np.ndarray, np.ndarray, bool]:
    """成分列表 → (收盘矩阵列下标, 权重, 是否按指数权重)。

    无收盘序列的成分不进入列下标（计入成分数、不计有效样本）。

    Args:
        members: 当日成分（含 stock_code/weight）。
        stock_index: 个股代码 → 收盘矩阵列下标。
        weighting_mode: index_weight 时成分权重齐全才按权重，否则等权。

    Returns:
        按成分顺序排列的列下标、权重与加权口径。
    """
    use_index_weight = weighting_mode == "index_weight" and all(
        member.get("weight") is not None and float(member["weight"]) >= 0 for member in members
    )
    columns: list[int] = []
    weights: list[float] = []
    for member in members:
        column = stock_index.get(member["stock_code"])
        if column is None:
            continue
        columns.append(column)
        weights.append(float(member["weight"]) if use_index_weight else 1.0)
    return np.array(columns, dtype=np.intp), np.array(weights, dtype=np.float64), use_index_weight


def _sequential_sum(values: np.ndarray) -> float:
    """按元素顺序逐个累加（与逐成分累加的浮点结果逐位一致）。

    Args:
        values: 一维数组。

    Returns:
        累加和；空数组为 0.0。
    """
    # cumsum 严格按顺序累加，sum 的成对求和会在末位产生差异
    return float(np.cumsum(values)[-1]) if values.size else 0.0


def _trend_states(closes: np.ndarray, window: int) -> tuple[np.ndarray, np.ndarray]:
    """逐交易日、逐个股判定均线样本是否有效以及收盘是否站上均线。

    窗口内（含当日）任一交易日缺收盘即为无效样本，不回退、不压缩窗口；窗口和按
    交易日顺序逐日累加，均线与逐日求和后除以窗口长度的结果逐位一致。

    Args:
        closes: 交易日 × 个股 收盘矩阵（缺失为 NaN）。
        window: 均线窗口（交易日）。

    Returns:
        (有效样本掩码, 站上均线掩码)，形状同 closes；窗口未满的交易日全部无效。
    """
    rows, cols = closes.shape
    valid = np.zeros((rows, cols), dtype=bool)
    bullish = np.zeros((rows, cols), dtype=bool)
    if window < 1 or rows < window:
        return valid, bullish
    span = rows - window + 1
    total = np.zeros((span, cols), dtype=np.float64)
    for offset in range(window):
        total += closes[offset : offset + span]
    latest = closes[window - 1 :]
    complete = np.isfinite(total)
    valid[window - 1 :] = complete
    with np.errstate(invalid="ignore"):
        bullish[window - 1 :] = complete & (latest > total / window)
    return valid, bullish


def _align_closes(closes_panel: dict[str, Any], ordered_dates: list[date]) -> np.ndarray:
    """把收盘面板按计算交易日轴重排（面板缺少的交易日整行为 NaN）。

    Args:
        closes_panel: ``{"dates", "stock_index", "values"}`` 收盘面板。
        ordered_dates: 计算交易日轴（升序）。

    Returns:
        行与 ordered_dates 对齐的收盘矩阵。
    """
    values: np.ndarray = closes_panel["values"]
    panel_dates = list(closes_panel["dates"])
    if panel_dates == ordered_dates:
        return values
    position = {day: i for i, day in enumerate(panel_dates)}
    aligned = np.full((len(ordered_dates), values.shape[1]), np.nan, dtype=np.float64)
    for row, day in enumerate(ordered_dates):
        source = position.get(day)
        if source is not None:
            aligned[row] = values[source]
    return aligned


class IndexDiffusionRatioComputer:
    """指数成分 MA 扩散占比（默认 160/150/25，成分权重优先）。

    均线状态只依赖收盘面板，与指数无关：同一计算器对同一面板逐指数调用时只算一次。
    """

    def __init__(self) -> None:
        """初始化均线状态缓存（弱引用收盘矩阵，不延长面板生命周期）。"""
        self._state_cache: (
            tuple[weakref.ref[np.ndarray], list[date], int, np.ndarray, np.ndarray] | None
        ) = None

    @property
    def spec(self) -> FactorSpec:
        """返回指数成分扩散的因子元数据。"""
        return FactorSpec(
            factor_id="index_diffusion_ratio",
            name="指数成分扩散占比",
            category="breadth",
            version="2.0.0",
            description=(
                "指数成分股收盘价站上 160 日均线的广度，先取 150 日快线，再对"
                "快线取 25 日慢线；numeric 为快线（0-100），payload 提供慢线与"
                "多头交叉状态。成分权重齐全时按指数权重加权，否则等权。"
            ),
            required_data=["index_membership", "stock_closes"],
            lookback_days=650,
            value_shape="asset",
            usage=[USAGE_SCORE, USAGE_FILTER, USAGE_RANK],
            default_params=_default_diffusion_params(),
            # 快线为成分占比（0-100）
            native_0_100=True,
            # 160 日均线 + 150 日快线 + 25 日慢线首尾相接：160 + 150 + 25 - 2
            panel_window_days=333,
        )

    def _trend_states(
        self,
        closes_panel: dict[str, Any],
        ordered_dates: list[date],
        trend_window: int,
    ) -> tuple[np.ndarray, np.ndarray]:
        """返回计算轴上的均线有效 / 站上均线掩码（同一面板与交易日轴复用缓存）。

        Args:
            closes_panel: 收盘面板；为空时所有样本无效。
            ordered_dates: 计算交易日轴（升序）。
            trend_window: 均线窗口。

        Returns:
            (有效样本掩码, 站上均线掩码)，行与 ordered_dates 对齐。
        """
        values = closes_panel.get("values")
        if values is None:
            empty = np.zeros((len(ordered_dates), 0), dtype=bool)
            return empty, empty
        # 读一次再比较，并发请求替换缓存时不会读到另一面板的半份状态
        cached = self._state_cache
        if (
            cached is not None
            and cached[0]() is values
            and cached[1] == ordered_dates
            and cached[2] == trend_window
        ):
            return cached[3], cached[4]
        valid, bullish = _trend_states(_align_closes(closes_panel, ordered_dates), trend_window)
        self._state_cache = (weakref.ref(values), list(ordered_dates), trend_window, valid, bullish)
        return valid, bullish

    def compute(self, index_code: str, trade_date: date, ctx: FactorContext) -> FactorValue:
        """计算单日指数成分扩散占比。"""
        dates = list(ctx.panels.get("calculation_dates") or [trade_date])
        values = self.compute_batch(index_code, dates, ctx)
        return values.get(trade_date, FactorValue(factor_id=self.spec.factor_id, numeric=None))

    def compute_batch(
        self,
        index_code: str,
        dates: list[date],
        ctx: FactorContext,
    ) -> dict[date, FactorValue]:
        """批量计算多个交易日的指数成分扩散占比。"""
        params = self.spec.default_params
        trend_window = int(params["trend_window"])
        fast_window = int(params["fast_window"])
        slow_window = int(params["slow_window"])
        weighting_mode = str(params["weighting_mode"])
        closes_panel = ctx.panels.get("stock_closes") or {}
        membership = ctx.panels.get("index_membership") or {}
        daily_members = membership.get(index_code) or {}
        stock_index: dict[str, int] = closes_panel.get("stock_index") or {}

        logger.debug(
            "扩散因子开始计算: index=%s dates=%d trend=%d fast=%d slow=%d closes=%d",
            index_code,
            len(ordered_dates := sorted(set(dates))),
            trend_window,
            fast_window,
            slow_window,
            len(stock_index),
        )
        valid_state, bullish_state = self._trend_states(closes_panel, ordered_dates, trend_window)
        # 同一生效区间的成分列表在各交易日共享，列下标与权重按列表对象只构造一次
        vectors: dict[int, tuple[np.ndarray, np.ndarray, bool]] = {}
        ratio_by_date: dict[date, float | None] = {}
        diagnostics: dict[date, dict[str, int | float | None]] = {}
        for row, trade_date in enumerate(ordered_dates):
            members = daily_members.get(trade_date) or []
            member_count = len(members)
            if not members:
                ratio_by_date[trade_date] = None
                diagnostics[trade_date] = {
                    "member_count": 0,
                    "valid_sample_count": 0,
                    "missing_sample_count": 0,
                    "bullish_sample_count": 0,
                    "raw_ratio": None,
                    "weighting_mode": "equal",
                }
                continue
            vector = vectors.get(id(members))
            if vector is None:
                vector = _member_vector(members, stock_index, weighting_mode)
                vectors[id(members)] = vector
            columns, weights, use_index_weight = vector
            # 均线窗口必须精确命中每个交易日，停牌/缺口不回退、不压缩窗口（见 _trend_states）
            valid_mask = valid_state[row, columns]
            bullish_mask = bullish_state[row, columns]
            valid = int(valid_mask.sum())
            bullish = int(bullish_mask.sum())
            valid_weight = _sequential_sum(weights[valid_mask])
            bullish_weight = _sequential_sum(weights[bullish_mask])
            ratio_by_date[trade_date] = bullish_weight / valid_weight if valid_weight > 0 else None
            diagnostics[trade_date] = {
                "member_count": member_count,
                "valid_sample_count": valid,
                "missing_sample_count": member_count - valid,
                "bullish_sample_count": bullish,
                "raw_ratio": ratio_by_date[trade_date],
                "weighting_mode": "index_weight" if use_index_weight else "equal",
            }
            logger.debug(
                "扩散原始占比: index=%s date=%s members=%d valid=%d bullish=%d ratio=%s weighting=%s",
                index_code,
                trade_date,
                member_count,
                valid,
                bullish,
                ratio_by_date[trade_date],
                diagnostics[trade_date]["weighting_mode"],
            )

        fast_by_date: dict[date, float | None] = {}
        fast_valid_days_by_date: dict[date, int] = {}
        for i, trade_date in enumerate(ordered_dates):
            fast_dates = ordered_dates[max(0, i - fast_window + 1) : i + 1]
            fast_values = [ratio_by_date[day] for day in fast_dates]
            fast_complete = len(fast_values) == fast_window and all(
                value is not None for value in fast_values
            )
            fast_by_date[trade_date] = sum(fast_values) / fast_window if fast_complete else None
            fast_valid_days_by_date[trade_date] = sum(value is not None for value in fast_values)

        result: dict[date, FactorValue] = {}
        for i, trade_date in enumerate(ordered_dates):
            fast_value = fast_by_date[trade_date]
            slow_dates = ordered_dates[max(0, i - slow_window + 1) : i + 1]
            slow_values = [fast_by_date[day] for day in slow_dates]
            slow_complete = len(slow_values) == slow_window and all(
                value is not None for value in slow_values
            )
            slow_value = sum(slow_values) / slow_window if slow_complete else None
            numeric = round(fast_value * 100.0, 4) if fast_value is not None else None
            current = diagnostics[trade_date]
            result[trade_date] = FactorValue(
                factor_id=self.spec.factor_id,
                numeric=numeric,
                payload={
                    **current,
                    "fast_value": round(fast_value * 100.0, 4) if fast_value is not None else None,
                    "slow_value": round(slow_value * 100.0, 4) if slow_value is not None else None,
                    "bullish": fast_value > slow_value
                    if slow_value is not None and fast_value is not None
                    else None,
                    "fast_valid_days": fast_valid_days_by_date[trade_date],
                    "fast_window_complete": fast_value is not None,
                    "slow_window_complete": slow_complete,
                    "trend_window": trend_window,
                    "fast_window": fast_window,
                    "slow_window": slow_window,
                    "calculation_version": _INDEX_DIFFUSION_CALCULATION_VERSION,
                },
            )
            logger.debug(
                "扩散因子完成: index=%s date=%s raw=%s fast=%s slow=%s numeric=%s "
                "fast_valid=%d fast_complete=%s slow_complete=%s",
                index_code,
                trade_date,
                current["raw_ratio"],
                fast_value,
                slow_value,
                numeric,
                fast_valid_days_by_date[trade_date],
                fast_value is not None,
                slow_complete,
            )
        return result


class RRGIndustryMatchComputer:
    """RRG 行业轮动匹配度（指数成分行业暴露与选中行业集合的重合占比）。"""

    @property
    def spec(self) -> FactorSpec:
        """返回 RRG 行业匹配的因子元数据。"""
        return FactorSpec(
            factor_id="rrg_industry_match_score",
            name="RRG行业轮动匹配度",
            category="relative_strength",
            version="1.1.0",
            description=(
                "先在全部活跃申万一级行业上按研报信号（默认 diffusion_rrg）"
                "选出目标行业集合，再按指数成分股的申万行业暴露计算与选中"
                "集合的重合占比（0-100）。行业面板 warm-up 不足或无成分/"
                "行业归属数据时返回 None。"
            ),
            required_data=[
                "industry_selection",
                "index_industry_exposure",
            ],
            # 行业选择直接消费面板装配层从原始数据计算出的结果，
            # 不要求引擎为本因子扩大指数行情回望窗口
            lookback_days=90,
            value_shape="asset",
            usage=[USAGE_SCORE, USAGE_FILTER, USAGE_RANK],
            default_params=_default_rrg_match_params(),
            # 重合占比口径（0-100）
            native_0_100=True,
            # 只用目标日的行业选择与成分暴露；行业选择的 warm-up 由行业面板自行向前取数
            panel_window_days=1,
        )

    def compute(self, index_code: str, trade_date: date, ctx: FactorContext) -> FactorValue:
        """计算单日 RRG 行业轮动匹配度。"""
        dates = list(ctx.panels.get("calculation_dates") or [trade_date])
        values = self.compute_batch(index_code, dates, ctx)
        return values.get(trade_date, FactorValue(factor_id=self.spec.factor_id, numeric=None))

    def compute_batch(
        self,
        index_code: str,
        dates: list[date],
        ctx: FactorContext,
    ) -> dict[date, FactorValue]:
        """批量计算多个交易日的 RRG 行业轮动匹配度。"""
        selections = ctx.panels.get("industry_selection") or {}
        exposures = ctx.panels.get("index_industry_exposure") or {}
        exposure_meta = ctx.panels.get("index_industry_exposure_meta") or {}
        logger.debug(
            "RRG匹配开始计算: index=%s dates=%d selection_dates=%d exposure_dates=%d",
            index_code,
            len(dates),
            len(selections),
            len(exposures.get(index_code) or {}),
        )
        result: dict[date, FactorValue] = {}
        for trade_date in dates:
            selected = selections.get(trade_date) or {}
            exposure = (exposures.get(index_code) or {}).get(trade_date) or {}
            meta = (exposure_meta.get(index_code) or {}).get(trade_date) or {}
            if not selected or not exposure:
                logger.debug(
                    "RRG匹配缺少输入: index=%s date=%s selected=%d exposure_industries=%d",
                    index_code,
                    trade_date,
                    len(selected),
                    len(exposure),
                )
                result[trade_date] = FactorValue(
                    factor_id=self.spec.factor_id,
                    numeric=None,
                    payload={
                        "selected_count": len(selected),
                        "selected_industries": sorted(selected),
                        "exposure_industries": sorted(exposure),
                        "missing_reason": (
                            "selection_missing" if not selected else "exposure_missing"
                        ),
                        "member_count": meta.get("member_count"),
                        "mapped_member_count": meta.get("mapped_member_count"),
                        "unmapped_member_count": meta.get("unmapped_member_count"),
                        "industry_coverage": meta.get("industry_coverage"),
                        "weighting_mode": meta.get("weighting_mode"),
                        "calculation_version": _RRG_MATCH_CALCULATION_VERSION,
                    },
                )
                continue
            total = sum(value for value in exposure.values() if value is not None)
            if total <= 0:
                logger.debug(
                    "RRG匹配暴露总量无效: index=%s date=%s total=%s", index_code, trade_date, total
                )
                result[trade_date] = FactorValue(
                    factor_id=self.spec.factor_id,
                    numeric=None,
                    payload={
                        "selected_count": len(selected),
                        "selected_industries": sorted(selected),
                        "exposure_industries": sorted(exposure),
                        "missing_reason": "invalid_exposure_total",
                        "total_exposure": round(total, 6),
                        "member_count": meta.get("member_count"),
                        "mapped_member_count": meta.get("mapped_member_count"),
                        "unmapped_member_count": meta.get("unmapped_member_count"),
                        "industry_coverage": meta.get("industry_coverage"),
                        "weighting_mode": meta.get("weighting_mode"),
                        "calculation_version": _RRG_MATCH_CALCULATION_VERSION,
                    },
                )
                continue
            matched = sum(
                value
                for industry, value in exposure.items()
                if value is not None and industry in selected
            )
            result[trade_date] = FactorValue(
                factor_id=self.spec.factor_id,
                numeric=round(matched / total * 100.0, 4),
                payload={
                    "selected_count": len(selected),
                    "selected_industries": sorted(selected),
                    "exposure_industries": sorted(exposure),
                    "matched_exposure": round(matched, 6),
                    "total_exposure": round(total, 6),
                    "member_count": meta.get("member_count"),
                    "mapped_member_count": meta.get("mapped_member_count"),
                    "unmapped_member_count": meta.get("unmapped_member_count"),
                    "industry_coverage": meta.get("industry_coverage"),
                    "weighting_mode": meta.get("weighting_mode"),
                    "calculation_version": _RRG_MATCH_CALCULATION_VERSION,
                },
            )
            logger.debug(
                "RRG匹配完成: index=%s date=%s selected=%d matched=%s total=%s score=%s coverage=%s",
                index_code,
                trade_date,
                len(selected),
                matched,
                total,
                result[trade_date].numeric,
                meta.get("industry_coverage"),
            )
        return result
