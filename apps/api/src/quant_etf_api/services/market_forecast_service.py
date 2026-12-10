"""个人市场预测（未来一个月情景路径）的上下文、验证、发布、查询与到期结算。"""

from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy.orm import Session

from quant_etf_api.domain.research.market_forecast import (
    BASE_RATE_DEVIATION_LIMIT_PCT,
    DATA_GRACE_TRADE_DAYS,
    NEUTRAL_BAND_PCT,
    PATH_FORECAST_DAYS,
    PATH_FORECAST_HORIZON,
    PATH_RESOLUTION_CALIBER,
    STYLE_OUTCOMES,
    STYLE_PAIRS,
    BaseRateDimension,
    ForecastOutcomeMetrics,
    ResolutionRule,
    ScoredOutcome,
    ScoredStyle,
    StylePair,
    compute_base_rates,
    evaluate_resolution_rules,
    ratio_price_series,
    resolve_forecast_outcome,
    return_metrics,
    score_scenario_paths,
    score_style_view,
    style_axes_alignment,
    style_base_rates,
    style_ratio_change_pct,
    summarize_scorecard,
    summarize_style_scorecard,
)
from quant_etf_api.domain.technical.overlay import OverlayParams
from quant_etf_api.domain.technical.weekly import DailyBarInput, aggregate_weekly
from quant_etf_api.infra.db.models.market_research import (
    MarketForecastHorizonModel,
    MarketForecastOutcomeModel,
    MarketForecastRevisionModel,
    MarketForecastRunModel,
)
from quant_etf_api.infra.db.repositories.daily_report import DailyReportRepository
from quant_etf_api.infra.db.repositories.index_daily_bar import IndexDailyBarRepository
from quant_etf_api.infra.db.repositories.market_research import MarketForecastRepository
from quant_etf_api.infra.time import utcnow_aware
from quant_etf_api.schemas.market_research import (
    ChartPattern,
    FeatureRef,
    ForecastInvalidationView,
    ForecastOutcomeView,
    ForecastPathHistoryItem,
    ForecastPathHistoryResponse,
    ForecastResolveResponse,
    ForecastScorecardResponse,
    ForecastScorecardRow,
    ForecastWaitingItem,
    HorizonBaseRates,
    MarketForecastContext,
    MarketForecastDetail,
    MarketForecastListResponse,
    MarketForecastSummary,
    PatternTimeframe,
    ScenarioPathForecastContent,
    StructuredRule,
    StyleScorecardRow,
    pattern_timeframe_for_bars,
)
from quant_etf_api.services.market_feature_service import MarketFeatureService
from quant_etf_api.services.technical_overlay_service import (
    TechnicalOverlayError,
    TechnicalOverlayNotFound,
    TechnicalOverlayService,
)

_PATH_PRIMARY_INDEX = "000001"
_FORECAST_INDEX_CODES = (_PATH_PRIMARY_INDEX, "000300", "000905", "000852", "000688")
"""特征快照与历史基率覆盖的指数：情景路径主指数上证综指加四个核心宽基。"""
_RECENT_BAR_COUNT = 120
"""日线根数：覆盖中期形态上限（120 根），使窗口内形态的级别可以按实际根数校验。"""
_RECENT_WEEK_COUNT = 60
"""周线根数（约 14 个月）：用于判断形态前置趋势与大级别背景。"""
_BAR_LOOKBACK_DAYS = 760
"""主指数日线回看自然日：覆盖 60 根周线加最长周均线（40 周）预热，也覆盖日线 MA60 预热。"""
_STANDARD_FEATURE_REFS: list[dict[str, Any]] = [
    {"source": "market", "key": "advance_ratio_pct", "params": {}},
    {"source": "market", "key": "median_change_pct", "params": {}},
    {"source": "market", "key": "turnover_billion", "params": {}},
    {"source": "market", "key": "turnover_vs_20d_pct", "params": {}},
    {"source": "market", "key": "limit_up", "params": {}},
    {"source": "market", "key": "limit_down", "params": {}},
    {"source": "index", "key": "return_1d", "params": {}},
    {"source": "index", "key": "return_5d", "params": {}},
    {"source": "index", "key": "return_20d", "params": {}},
    {"source": "index", "key": "return_60d", "params": {}},
    {"source": "index", "key": "rolling_low_distance_252d", "params": {}},
    {"source": "factor", "key": "sma", "params": {"period": 20}},
    {"source": "factor", "key": "sma", "params": {"period": 60}},
    {"source": "factor", "key": "rsi", "params": {"period": 14}},
    {
        "source": "factor",
        "key": "macd",
        "params": {
            "fast_period": 12,
            "slow_period": 26,
            "signal_period": 9,
            "output": "hist",
        },
    },
    {
        "source": "factor",
        "key": "kdj",
        "params": {
            "period": 9,
            "k_smooth": 3,
            "d_smooth": 3,
            "output": "j",
        },
    },
    {"source": "factor", "key": "volatility", "params": {"period": 20}},
    {"source": "factor", "key": "volume_ratio", "params": {"period": 20}},
    # 趋势 / 横盘环境：判断趋势类与震荡类信号哪一类有效；趋势强度与历史基率的分档维度同口径
    {
        "source": "factor",
        "key": "trend_regime",
        "params": {"period": 60, "output": "trend_strength"},
    },
    {
        "source": "factor",
        "key": "trend_regime",
        "params": {"period": 60, "output": "range_strength"},
    },
]
"""个人预测 context 的特征清单：只含价格、成交与由二者计算的技术指标（个人预测是纯技术判断）。

``features`` 快照只输出这些特征；估值、资金流、期权 PCR、期货基差和含 PCR 的情绪温度不进入
context，也不能写进 ``invalidation_rules``（见 ``_NON_TECHNICAL_FEATURE_KEYS``）。
"""
_STANDARD_FEATURE_KEYS: frozenset[str] = frozenset(
    MarketFeatureService.feature_key(item) for item in _STANDARD_FEATURE_REFS
)
_NON_TECHNICAL_FEATURE_KEYS: frozenset[str] = frozenset(
    {
        "market.sentiment_score",
        "market.main_net_inflow_billion",
        "market.option_pcr",
        "market.if_basis",
        "index.valuation_percentile",
    }
)
"""日报结构化规则可用、但不属于价格与成交的特征，个人预测推翻条件不得引用。"""

_BASE_RATE_START = date(2016, 1, 1)
_BASE_RATE_REFS: dict[str, dict[str, Any]] = {
    "trend": {
        "source": "factor",
        "key": "trend_regime",
        "params": {"period": 60, "output": "trend_strength"},
    },
    "rsi": {"source": "factor", "key": "rsi", "params": {"period": 14}},
    "volatility": {"source": "factor", "key": "volatility", "params": {"period": 20}},
}
_BASE_RATE_DIMENSIONS: tuple[BaseRateDimension, ...] = (
    BaseRateDimension(
        name="trend_strength_60",
        label="60日趋势",
        feature_key=MarketFeatureService.feature_key(_BASE_RATE_REFS["trend"]),
        bucket_labels=("偏弱", "中性", "偏强"),
    ),
    BaseRateDimension(
        name="rsi_14",
        label="RSI14 ",
        feature_key=MarketFeatureService.feature_key(_BASE_RATE_REFS["rsi"]),
        edges=(30.0, 70.0),
        bucket_labels=("<30", "30–70", ">70"),
    ),
    BaseRateDimension(
        name="volatility_20",
        label="20日波动",
        feature_key=MarketFeatureService.feature_key(_BASE_RATE_REFS["volatility"]),
        bucket_labels=("偏低", "中等", "偏高"),
    ),
)


class MarketForecastError(ValueError):
    """预测上下文或内容校验失败。"""


class MarketForecastService:
    """编排个人预测从上下文到结算的完整生命周期。"""

    def __init__(self, db: Session) -> None:
        """初始化服务。"""
        self._db = db
        self._repo = MarketForecastRepository(db)
        self._daily_repo = DailyReportRepository(db)
        self._bars = IndexDailyBarRepository(db)
        self._features = MarketFeatureService(db)
        self._overlay = TechnicalOverlayService(db)

    def context(self, as_of_trade_date: date) -> MarketForecastContext:
        """构建生成预测所需的只读上下文。"""
        report = self._daily_repo.latest_published(as_of_trade_date)
        if report is None or report.report_date != as_of_trade_date:
            raise MarketForecastError(f"{as_of_trade_date} 没有可用的已发布日报")
        # 快照行总是带出全部全市场与指数特征，这里裁到纯技术清单
        features = {
            code: {key: value for key, value in row.items() if key in _STANDARD_FEATURE_KEYS}
            for code, row in self._features.current_snapshot(
                list(_FORECAST_INDEX_CODES),
                as_of_trade_date,
                [dict(item) for item in _STANDARD_FEATURE_REFS],
            ).items()
        }
        base_rates = self._base_rates(as_of_trade_date)
        path_dates = self._daily_repo.future_trading_dates(as_of_trade_date, PATH_FORECAST_DAYS)
        if len(path_dates) < PATH_FORECAST_DAYS:
            raise MarketForecastError("交易日历不足以生成未来 20 个交易日的情景路径")
        primary_bars = self._primary_bars(_PATH_PRIMARY_INDEX, as_of_trade_date)
        recent_bars = self._recent_bars(primary_bars)
        if not recent_bars or recent_bars[-1]["trade_date"] != as_of_trade_date.isoformat():
            raise MarketForecastError(f"{_PATH_PRIMARY_INDEX} 缺少 {as_of_trade_date} 的日线")
        recent_weekly_bars = aggregate_weekly(primary_bars, _RECENT_WEEK_COUNT)
        technical_structure = self._technical_structure(
            _PATH_PRIMARY_INDEX, as_of_trade_date, date.fromisoformat(recent_bars[0]["trade_date"])
        )
        prior_path = self._prior_path_forecast(as_of_trade_date)
        style_pairs = self._style_pairs(as_of_trade_date, prior_path)
        feature_payload = self._feature_payload(
            features=features,
            base_rates=base_rates,
            path_dates=path_dates,
            recent_bars=recent_bars,
            recent_weekly_bars=recent_weekly_bars,
            technical_structure=technical_structure,
            style_pairs=style_pairs,
        )
        return MarketForecastContext(
            as_of_trade_date=report.report_date,
            daily_report_id=report.report_id,
            daily_report_revision_no=report.revision_no,
            fact_snapshot_hash=report.fact_snapshot_hash,
            readiness_status=report.readiness_status,
            data_cutoff=f"{report.report_date.isoformat()} 收盘",
            feature_snapshot_hash=self._features.feature_snapshot_hash(feature_payload),
            features=features,
            warnings=list((report.content_json or {}).get("warnings") or []),
            base_rates=base_rates,
            feature_catalog=[
                FeatureRef.model_validate(item) for item in _STANDARD_FEATURE_REFS
            ],
            primary_index_code=_PATH_PRIMARY_INDEX,
            path_dates=path_dates,
            recent_bars=recent_bars,
            recent_weekly_bars=recent_weekly_bars,
            technical_structure=technical_structure,
            prior_path_forecast=prior_path,
            style_pairs=style_pairs,
        )

    @staticmethod
    def _feature_payload(
        *,
        features: dict[str, Any],
        base_rates: list[HorizonBaseRates],
        path_dates: list[date],
        recent_bars: list[dict[str, Any]],
        recent_weekly_bars: list[dict[str, Any]],
        technical_structure: dict[str, Any] | None,
        style_pairs: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """组装计算特征快照哈希的行情事实（生成 context 与核对 context 文件共用）。"""
        return {
            "features": features,
            "base_rates": [item.model_dump(mode="json") for item in base_rates],
            "path_dates": [item.isoformat() for item in path_dates],
            "recent_bars": recent_bars,
            "recent_weekly_bars": recent_weekly_bars,
            "technical_structure": technical_structure,
            # 上一版判断不属于行情事实，和 prior_path_forecast 一样不进快照哈希
            "style_pairs": [
                {key: value for key, value in item.items() if key != "prior_view"}
                for item in style_pairs
            ],
        }

    def check_context_file(self, context: MarketForecastContext) -> None:
        """核对 ``context`` 命令写出的上下文文件未被改动：按文件内的行情事实重算特征快照哈希。

        只证明文件自洽，不证明数据库在生成之后没有变化；发布时总是重新生成 context 再校验。

        Raises:
            MarketForecastError: 重算的哈希与文件记录不一致。
        """
        payload = self._feature_payload(
            features=context.features,
            base_rates=context.base_rates,
            path_dates=context.path_dates,
            recent_bars=context.recent_bars,
            recent_weekly_bars=context.recent_weekly_bars,
            technical_structure=context.technical_structure,
            style_pairs=context.style_pairs,
        )
        if self._features.feature_snapshot_hash(payload) != context.feature_snapshot_hash:
            raise MarketForecastError("context 文件内容与其特征快照哈希不一致，请重新运行 context")

    def _close_map(self, index_code: str, start: date, end: date) -> dict[date, float]:
        """读取指数区间内的收盘价，按交易日索引。"""
        return {
            item.trade_date: float(item.close_price)
            for item in self._bars.find_by_code_date_range(index_code, start, end)
            if item.close_price is not None and float(item.close_price) > 0
        }

    def _style_pairs(
        self, as_of_trade_date: date, prior_path: dict[str, Any] | None
    ) -> list[dict[str, Any]]:
        """固定风格对截至基准日的比值事实，供判断 ``style_views``。

        比值 = 分子收盘 / 分母收盘，只取两条腿都有行情的交易日。每对给出最近 120 根比值与
        MA5/10/20/60、两条腿收盘、5/20/60/120 日比值变化、距 250 日比值高低点、2016 年起的
        20 日三分类无条件频率，以及上一版该轴判断。

        Raises:
            MarketForecastError: 任一条腿缺少基准日行情时抛出。
        """
        prior_views = {
            str(item.get("pair_key")): item
            for item in (prior_path or {}).get("style_views") or []
        }
        result: list[dict[str, Any]] = []
        for pair in STYLE_PAIRS.values():
            numerator = self._close_map(pair.numerator_code, _BASE_RATE_START, as_of_trade_date)
            denominator = self._close_map(
                pair.denominator_code, _BASE_RATE_START, as_of_trade_date
            )
            for code, closes in (
                (pair.numerator_code, numerator),
                (pair.denominator_code, denominator),
            ):
                if as_of_trade_date not in closes:
                    raise MarketForecastError(
                        f"{pair.label}缺少 {code} 在 {as_of_trade_date} 的日线"
                    )
            dates = sorted(set(numerator) & set(denominator))
            nums = [numerator[day] for day in dates]
            dens = [denominator[day] for day in dates]
            facts = self._style_pair_facts(pair, dates, nums, dens, prior_views.get(pair.key))
            facts["ratio_structure"] = self._ratio_structure(pair, dates, nums, dens)
            facts["legs"] = [
                self._style_leg_facts(code, role, as_of_trade_date)
                for code, role in (
                    (pair.numerator_code, "numerator"),
                    (pair.denominator_code, "denominator"),
                )
            ]
            result.append(facts)
        return result

    def _ratio_structure(
        self, pair: StylePair, dates: list[date], nums: list[float], dens: list[float]
    ) -> dict[str, Any]:
        """比值本身的技术结构（只有收盘的序列：高 = 低 = 收），口径与指数叠加一致。

        计算失败时 ``overlay`` 为空并在 ``errors`` 中说明，不中断 context 生成。
        """
        result: dict[str, Any] = {"overlay": None, "errors": []}
        try:
            overlay = self._overlay.overlay_series(
                f"{pair.numerator_code}/{pair.denominator_code}",
                dates,
                ratio_price_series([num / den for num, den in zip(nums, dens, strict=True)]),
                OverlayParams(),
            )
            result["overlay"] = overlay.model_dump(mode="json", exclude={"notes", "params"})
        except (TechnicalOverlayError, TechnicalOverlayNotFound, ValueError) as exc:
            result["errors"].append(f"比值技术结构：{exc}")
        return result

    def _style_leg_facts(
        self, index_code: str, role: str, as_of_trade_date: date
    ) -> dict[str, Any]:
        """风格对一条腿的形态事实：与上证相同口径的日线、周线与技术结构。"""
        bars = self._primary_bars(index_code, as_of_trade_date)
        recent = self._recent_bars(bars)
        if not recent or recent[-1]["trade_date"] != as_of_trade_date.isoformat():
            raise MarketForecastError(f"{index_code} 缺少 {as_of_trade_date} 的日线")
        return {
            "index_code": index_code,
            "role": role,
            "last_close": recent[-1]["close"],
            "recent_bars": recent,
            "recent_weekly_bars": aggregate_weekly(bars, _RECENT_WEEK_COUNT),
            "technical_structure": self._technical_structure(
                index_code, as_of_trade_date, date.fromisoformat(recent[0]["trade_date"])
            ),
        }

    @staticmethod
    def _style_pair_facts(
        pair: StylePair,
        dates: list[date],
        nums: list[float],
        dens: list[float],
        prior_view: dict[str, Any] | None,
    ) -> dict[str, Any]:
        """把一组风格对的对齐收盘整理为 context 事实。"""
        ratios = [num / den for num, den in zip(nums, dens)]

        def change(days: int) -> float | None:
            if len(ratios) <= days:
                return None
            return round((ratios[-1] / ratios[-1 - days] - 1.0) * 100.0, 2)

        def moving(index: int, period: int) -> float | None:
            if index + 1 < period:
                return None
            return round(sum(ratios[index - period + 1 : index + 1]) / period, 4)

        window = ratios[-250:]
        start = max(0, len(ratios) - _RECENT_BAR_COUNT)
        base = style_base_rates(nums, dens, pair_key=pair.key)
        return {
            "pair_key": pair.key,
            "label": pair.label,
            "numerator_code": pair.numerator_code,
            "numerator_name": pair.numerator_name,
            "denominator_code": pair.denominator_code,
            "denominator_name": pair.denominator_name,
            "neutral_band_pct": pair.neutral_band_pct,
            "last_ratio": round(ratios[-1], 4),
            "changes_pct": {f"{days}d": change(days) for days in (5, 20, 60, 120)},
            "distance_to_250d_high_pct": round((ratios[-1] / max(window) - 1.0) * 100.0, 2),
            "distance_to_250d_low_pct": round((ratios[-1] / min(window) - 1.0) * 100.0, 2),
            "base_rates": (
                None
                if base is None
                else {
                    **base,
                    "sample_start": dates[0].isoformat(),
                    "sample_end": dates[-1 - PATH_FORECAST_DAYS].isoformat(),
                }
            ),
            "recent_ratio_bars": [
                {
                    "trade_date": dates[index].isoformat(),
                    "ratio": round(ratios[index], 4),
                    "numerator_close": round(nums[index], 2),
                    "denominator_close": round(dens[index], 2),
                    **{f"ma{period}": moving(index, period) for period in (5, 10, 20, 60)},
                }
                for index in range(start, len(ratios))
            ],
            "prior_view": (
                None
                if prior_view is None
                else {
                    "probabilities": prior_view.get("probabilities"),
                    "call": prior_view.get("call"),
                    "last_ratio": prior_view.get("last_ratio"),
                    "key_levels": prior_view.get("key_levels") or [],
                    "confirmation": prior_view.get("confirmation"),
                    "invalidation": prior_view.get("invalidation"),
                }
            ),
        }

    def _technical_structure(
        self, index_code: str, as_of_trade_date: date, gap_start: date
    ) -> dict[str, Any]:
        """主指数截至基准日的确定性技术结构，与 K 线叠加和正式因子模板同一判定口径。

        包含趋势线、水平支撑阻力区、摆动高低点、形态事件（叠加缺省参数），``gap_start`` 起
        形成的严格跳空缺口及回补状态，以及 TD 序列状态。某一部分计算失败时在 ``errors``
        中记录原因、该部分为空，不中断 context 生成。

        Args:
            index_code: 主指数代码。
            as_of_trade_date: 基准日。
            gap_start: 缺口列表起始日（通常为日线窗口首日）。

        Returns:
            ``{"overlay", "gaps", "td_sequential", "errors"}``。
        """
        result: dict[str, Any] = {
            "overlay": None,
            "gaps": [],
            "td_sequential": None,
            "errors": [],
        }
        try:
            overlay = self._overlay.overlay(index_code, as_of_trade_date, OverlayParams())
            result["overlay"] = overlay.model_dump(mode="json", exclude={"notes"})
        except (TechnicalOverlayError, TechnicalOverlayNotFound) as exc:
            result["errors"].append(f"技术结构叠加：{exc}")
        try:
            gaps = self._overlay.gaps(index_code, gap_start, as_of_trade_date, 0.0)
            result["gaps"] = [item.model_dump(mode="json") for item in gaps.gaps]
        except (TechnicalOverlayError, TechnicalOverlayNotFound) as exc:
            result["errors"].append(f"跳空缺口：{exc}")
        try:
            result["td_sequential"] = self._overlay.td_status(index_code, as_of_trade_date)
        except (TechnicalOverlayError, TechnicalOverlayNotFound) as exc:
            result["errors"].append(f"TD 序列：{exc}")
        return result

    def _primary_bars(self, index_code: str, as_of_trade_date: date) -> list[DailyBarInput]:
        """读取主指数截至基准日的日线（升序），覆盖日线均线与周线均线的预热。"""
        rows = self._bars.find_by_code_date_range(
            index_code, as_of_trade_date - timedelta(days=_BAR_LOOKBACK_DAYS), as_of_trade_date
        )
        return [
            DailyBarInput(
                trade_date=item.trade_date,
                open=None if item.open_price is None else float(item.open_price),
                high=None if item.high_price is None else float(item.high_price),
                low=None if item.low_price is None else float(item.low_price),
                close=float(item.close_price),
                turnover=None if item.turnover is None else float(item.turnover),
            )
            for item in rows
            if item.close_price is not None
        ]

    def _recent_bars(self, bars: list[DailyBarInput]) -> list[dict[str, Any]]:
        """取最近 120 根日线，附 MA5/10/20/60，供形态识别。"""
        closes = [item.close for item in bars]
        result: list[dict[str, Any]] = []
        start = max(0, len(bars) - _RECENT_BAR_COUNT)
        for index in range(start, len(bars)):
            item = bars[index]
            moving = {
                f"ma{period}": (
                    round(sum(closes[index - period + 1 : index + 1]) / period, 2)
                    if index + 1 >= period
                    else None
                )
                for period in (5, 10, 20, 60)
            }
            result.append(
                {
                    "trade_date": item.trade_date.isoformat(),
                    "open": self._round_price(item.open),
                    "high": self._round_price(item.high),
                    "low": self._round_price(item.low),
                    "close": round(closes[index], 2),
                    "turnover_billion": (
                        None if item.turnover is None else round(item.turnover / 1e8, 1)
                    ),
                    **moving,
                }
            )
        return result

    @staticmethod
    def _round_price(value: Any) -> float | None:
        return None if value is None else round(float(value), 2)

    def _prior_path_forecast(self, as_of_trade_date: date) -> dict[str, Any] | None:
        """读取基准日之前最近一版情景路径预测；没有时返回空。"""
        row = self._repo.latest_horizon(PATH_FORECAST_HORIZON, as_of_trade_date)
        if row is None:
            return None
        content = row.content_json or {}
        run = self._repo.get_run(row.forecast_id)
        return {
            "horizon_id": row.horizon_id,
            "chain_id": row.chain_id,
            "as_of_trade_date": None if run is None else run.as_of_trade_date.isoformat(),
            "status": row.status,
            "base_scenario_key": content.get("base_scenario_key"),
            "pattern_state": content.get("pattern_state"),
            "patterns": content.get("patterns"),
            "key_levels": content.get("key_levels"),
            "scenarios": [
                {
                    "key": item.get("key"),
                    "label": item.get("label"),
                    "probability_pct": item.get("probability_pct"),
                    "direction": item.get("direction"),
                    "expected_path": item.get("expected_path"),
                    "path_points": item.get("path_points"),
                    "pattern_keys": item.get("pattern_keys"),
                }
                for item in content.get("scenarios")
            ],
            "style_views": content.get("style_views"),
        }

    def _check_bindings(
        self, content: ScenarioPathForecastContent, context: MarketForecastContext
    ) -> None:
        """校验预测绑定的日报、事实快照与特征快照。"""
        if content.daily_report_id != context.daily_report_id:
            raise MarketForecastError("预测绑定的日报 ID 与当前发布版本不一致")
        if content.fact_snapshot_hash != context.fact_snapshot_hash:
            raise MarketForecastError("预测事实快照已过期，请重新生成 context")
        if content.feature_snapshot_hash != context.feature_snapshot_hash:
            raise MarketForecastError("预测特征快照已过期，请重新生成 context")

    def validate_content(
        self,
        content: ScenarioPathForecastContent,
        context: MarketForecastContext | None = None,
    ) -> MarketForecastContext:
        """校验情景路径预测：绑定、路径日期、基率、推翻条件、判断链、概率调整、形态级别与风格对。

        Args:
            content: 待校验的预测内容。
            context: ``context`` 命令写出的上下文（调用方须先 ``check_context_file``），用于反复
                修改预测时快速校验；为空时按当前数据库重新生成。发布总是重新生成。

        Returns:
            校验所用的上下文。

        Raises:
            MarketForecastError: 校验不通过。
        """
        if context is None:
            context = self.context(content.as_of_trade_date)
        elif context.as_of_trade_date != content.as_of_trade_date:
            raise MarketForecastError(
                f"context 文件基准日 {context.as_of_trade_date} 与预测 {content.as_of_trade_date} 不一致"
            )
        self._check_bindings(content, context)
        if content.primary_index_code != context.primary_index_code:
            raise MarketForecastError(f"情景路径主指数必须是 {context.primary_index_code}")
        if content.path_dates != context.path_dates:
            raise MarketForecastError("路径日期与交易日历不一致，请使用 context 的 path_dates")
        last_close = float(context.recent_bars[-1]["close"])
        if abs(content.last_close - last_close) > 0.01:
            raise MarketForecastError(f"last_close 必须等于基准日收盘 {last_close}")
        self._check_base_rate(
            context,
            label="情景路径预测",
            index_code=content.primary_index_code,
            direction=content.direction,
            probability_pct=content.direction_probability_pct,
            reference_pct=content.reference_base_rate_pct,
            deviation_note=content.base_rate_deviation_note,
        )
        # 只在发布路径要求：存量预测内容仍按 schema 读取，不因缺少结构化推翻条件而无法展示
        if not content.invalidation_rules:
            raise MarketForecastError(
                "至少写一条结构化推翻条件 invalidation_rules（例如 index.close 跌破关键位），"
                "否则推翻只停留在文字，结算无法记 invalidated"
            )
        for rule in content.invalidation_rules:
            for condition in rule.conditions:
                ref = condition.feature.model_dump(mode="json")
                problem = MarketFeatureService.validate_feature_ref(ref)
                if problem:
                    raise MarketForecastError(f"推翻条件无法判定：{problem}")
                if MarketFeatureService.feature_key(ref) in _NON_TECHNICAL_FEATURE_KEYS:
                    raise MarketForecastError(
                        f"推翻条件只能引用价格、成交与技术指标，不能引用 {ref['source']}.{ref['key']}"
                    )
        prior = context.prior_path_forecast
        if prior is None:
            if content.revision_action != "initiated":
                raise MarketForecastError("首次情景路径预测必须使用 initiated")
        elif content.revision_action != "initiated":
            if content.previous_horizon_id != prior["horizon_id"]:
                raise MarketForecastError("未正确绑定上一版情景路径预测")
            if content.chain_id != prior["chain_id"]:
                raise MarketForecastError("延续判断不能切换判断链")
        elif content.chain_id == prior["chain_id"]:
            raise MarketForecastError("开启新判断链时必须使用新的 chain_id")
        self._check_probability_changes(content, prior)
        self._check_pattern_timeframes(content.patterns, context.recent_bars, "形态")
        self._check_style_views(content, context)
        return context

    @staticmethod
    def _check_style_views(
        content: ScenarioPathForecastContent, context: MarketForecastContext
    ) -> None:
        """风格对判断的比值、基率、概率变化与各腿形态级别如实对照 context（两轴齐全由 schema 保证）。"""
        facts = {str(item.get("pair_key")): item for item in context.style_pairs}
        for view in content.style_views:
            fact = facts.get(view.pair_key)
            if fact is None:
                raise MarketForecastError(f"context 缺少风格对 {view.pair_key}")
            label = str(fact.get("label") or view.pair_key)
            expected_ratio = float(fact["last_ratio"])
            if abs(view.last_ratio - expected_ratio) > 0.0001:
                raise MarketForecastError(f"{label} last_ratio 必须等于基准日比值 {expected_ratio}")
            base = fact.get("base_rates")
            if base is None:
                if view.reference_base_rate_pct is not None:
                    raise MarketForecastError(f"{label} 没有历史基率，reference_base_rate_pct 应为空")
            else:
                expected = float(base["rates_pct"][view.call])
                if (
                    view.reference_base_rate_pct is None
                    or abs(view.reference_base_rate_pct - expected) > 0.01
                ):
                    raise MarketForecastError(
                        f"{label} 的 reference_base_rate_pct 必须等于 context 中同类别频率 {expected}"
                    )
                deviation = abs(view.call_probability_pct - expected)
                if (
                    deviation > BASE_RATE_DEVIATION_LIMIT_PCT
                    and not (view.base_rate_deviation_note or "").strip()
                ):
                    raise MarketForecastError(
                        f"{label} 判断概率偏离历史基率 {deviation:.1f}pp，"
                        f"超过 {BASE_RATE_DEVIATION_LIMIT_PCT:.0f}pp，"
                        "必须填写 base_rate_deviation_note"
                    )
            prior = (fact.get("prior_view") or {}).get("probabilities")
            if prior:
                current = view.probabilities.as_dict()
                changed = any(
                    abs(float(prior.get(key) or 0) - current[key]) > 0.01
                    for key in STYLE_OUTCOMES
                )
                if changed and not (view.change_reason or "").strip():
                    raise MarketForecastError(
                        f"{label} 概率相对上一版有变化，必须填写 change_reason"
                    )
            ratio_bars = [
                {"trade_date": item["trade_date"]} for item in fact.get("recent_ratio_bars") or []
            ]
            MarketForecastService._check_pattern_timeframes(
                view.ratio_patterns, ratio_bars, f"{label}比值形态"
            )
            leg_facts = {str(item.get("index_code")): item for item in fact.get("legs") or []}
            for leg in view.legs:
                MarketForecastService._check_pattern_timeframes(
                    leg.patterns,
                    (leg_facts.get(leg.index_code) or {}).get("recent_bars") or [],
                    f"{label} {leg.index_code} 形态",
                )

    @staticmethod
    def _check_pattern_timeframes(
        patterns: list[ChartPattern], recent_bars: list[dict[str, Any]], owner: str
    ) -> None:
        """形态级别必须与形成期 K 线根数一致（上证、风格对比值与各条腿共用）。

        形成期起点落在 ``recent_bars`` 窗口内时按实际根数判定级别；起点早于窗口时只知道根数
        超过窗口长度，级别不得低于该下限对应的级别。

        Args:
            patterns: 待校验的形态。
            recent_bars: 该序列最近的日线（含 ``trade_date``）。
            owner: 报错中的形态归属，例如“形态”“规模轴 000852 形态”。
        """
        if not patterns or not recent_bars:
            return
        order: dict[PatternTimeframe, int] = {"short": 0, "intermediate": 1, "major": 2}
        labels: dict[PatternTimeframe, str] = {
            "short": "短期",
            "intermediate": "中期",
            "major": "大级别",
        }
        bar_dates = [str(item["trade_date"]) for item in recent_bars]
        for pattern in patterns:
            start = pattern.start_date.isoformat()
            if start > bar_dates[-1]:
                raise MarketForecastError(f"{owner} {pattern.key} 起点晚于基准日")
            if start >= bar_dates[0]:
                bars = sum(1 for item in bar_dates if item >= start)
                expected = pattern_timeframe_for_bars(bars)
                if pattern.timeframe != expected:
                    raise MarketForecastError(
                        f"{owner} {pattern.key} 形成期 {bars} 根 K 线，级别应为{labels[expected]}"
                    )
                continue
            floor = pattern_timeframe_for_bars(len(bar_dates) + 1)
            if order[pattern.timeframe] < order[floor]:
                raise MarketForecastError(
                    f"{owner} {pattern.key} 起点早于近 {len(bar_dates)} 根 K 线，"
                    f"级别不能低于{labels[floor]}"
                )

    @staticmethod
    def _check_probability_changes(
        content: ScenarioPathForecastContent, prior: dict[str, Any] | None
    ) -> None:
        """概率变化必须如实对照上一版：变动或新增的情景都要写明理由。"""
        previous: dict[str, float] = {
            str(item["key"]): float(item["probability_pct"] or 0)
            for item in (prior or {}).get("scenarios") or []
        }
        changes = {item.scenario_key: item for item in content.probability_changes}
        for scenario in content.scenarios:
            before = previous.get(scenario.key)
            change = changes.get(scenario.key)
            if prior is not None and (
                before is None or abs(before - scenario.probability_pct) > 0.01
            ):
                if change is None:
                    raise MarketForecastError(
                        f"情景 {scenario.key} 概率相对上一版有变化，必须写入 probability_changes"
                    )
            if change is None:
                continue
            if before is None and change.from_pct is not None:
                raise MarketForecastError(f"情景 {scenario.key} 是新增情景，from_pct 应为空")
            if before is not None and (
                change.from_pct is None or abs(change.from_pct - before) > 0.01
            ):
                raise MarketForecastError(
                    f"情景 {scenario.key} 的 from_pct 必须等于上一版概率 {before}"
                )
        current_keys = {item.key for item in content.scenarios}
        for key, change in changes.items():
            if key in current_keys:
                continue
            if key not in previous:
                raise MarketForecastError(f"probability_changes 引用了不存在的情景 {key}")
            if change.to_pct != 0:
                raise MarketForecastError(f"移除的情景 {key} 调整后概率应为 0")

    def _base_rates(self, as_of_trade_date: date) -> list[HorizonBaseRates]:
        """计算预测覆盖指数未来一个月的历史基率（只用指数与因子特征）。"""
        result: list[HorizonBaseRates] = []
        for code in _FORECAST_INDEX_CODES:
            dates, rows, closes = self._features.build_feature_series(
                index_code=code,
                start_date=_BASE_RATE_START,
                end_date=as_of_trade_date,
                feature_refs=list(_BASE_RATE_REFS.values()),
                include_market_features=False,
            )
            if not dates or dates[-1] != as_of_trade_date:
                continue
            rates = compute_base_rates(
                dates,
                closes,
                rows,
                current_row=rows[-1],
                dimensions=_BASE_RATE_DIMENSIONS,
            )
            if rates is None:
                continue
            result.append(
                HorizonBaseRates.model_validate(
                    {
                        "index_code": code,
                        "neutral_band_pct": NEUTRAL_BAND_PCT,
                        "sample_start": rates.sample_start,
                        "sample_end": rates.sample_end,
                        "unconditional": rates.unconditional.__dict__,
                        "conditional": [item.__dict__ for item in rates.conditional],
                    }
                )
            )
        return result

    @staticmethod
    def _check_base_rate(
        context: MarketForecastContext,
        *,
        label: str,
        index_code: str,
        direction: str,
        probability_pct: float,
        reference_pct: float | None,
        deviation_note: str | None,
    ) -> None:
        """校验预测引用的历史基率与偏离说明。

        主指数有基率时，``reference_base_rate_pct`` 必须原样等于同方向无条件频率；
        技术概率偏离超过阈值时必须写明理由。
        """
        rates = next(
            (
                item
                for item in context.base_rates
                if item.index_code == index_code
            ),
            None,
        )
        if rates is None:
            if reference_pct is not None:
                raise MarketForecastError(
                    f"{label} 的主指数没有历史基率，reference_base_rate_pct 应为空"
                )
            return
        expected = rates.unconditional.rates_pct[direction]  # type: ignore[index]
        if reference_pct is None or abs(reference_pct - expected) > 0.01:
            raise MarketForecastError(
                f"{label} 的 reference_base_rate_pct 必须等于 context 中"
                f" {index_code} 同方向无条件频率 {expected}"
            )
        deviation = abs(probability_pct - expected)
        if deviation > BASE_RATE_DEVIATION_LIMIT_PCT and not (deviation_note or "").strip():
            raise MarketForecastError(
                f"{label} 技术概率偏离历史基率 {deviation:.1f}pp，"
                f"超过 {BASE_RATE_DEVIATION_LIMIT_PCT:.0f}pp，必须填写 base_rate_deviation_note"
            )

    def publish(self, content: ScenarioPathForecastContent) -> MarketForecastDetail:
        """校验后发布不可变预测修订。"""
        self.validate_content(content)
        existing = self._repo.latest_published(content.as_of_trade_date, None)
        payload = content.model_dump(mode="json")
        content_hash = self._sha256_json(payload)
        if existing is not None and existing.content_hash == content_hash:
            detail = self.get_forecast(content.as_of_trade_date)
            if detail is None:
                raise MarketForecastError("幂等发布后无法读取预测")
            return detail
        self._write_forecast(content, payload, content_hash)
        try:
            self._repo.commit()
        except Exception:
            self._repo.rollback()
            raise
        detail = self.get_forecast(content.as_of_trade_date)
        if detail is None:
            raise MarketForecastError("预测发布后无法读取")
        return detail

    def _write_forecast(
        self,
        content: ScenarioPathForecastContent,
        payload: dict[str, Any],
        content_hash: str,
    ) -> None:
        """取代同日已发布版本，写入预测运行、一个月周期行与一条判断链事件。"""
        revision_no = self._repo.next_revision(content.as_of_trade_date)
        self._repo.supersede_published(content.as_of_trade_date)
        self._repo.add_run(
            MarketForecastRunModel(
                forecast_id=content.forecast_id,
                as_of_trade_date=content.as_of_trade_date,
                revision_no=revision_no,
                status="published",
                daily_report_id=content.daily_report_id,
                fact_snapshot_hash=content.fact_snapshot_hash,
                feature_snapshot_hash=content.feature_snapshot_hash,
                readiness_status=content.readiness_status,
                generator_version="personal-market-forecast/v2",
                payload_version=content.schema_version,
                generated_at=content.generated_at,
                verdict_title=content.verdict_title,
                content_json=payload,
                content_hash=content_hash,
            )
        )
        # 周期表通过外键引用预测运行；同一事务内必须先把父记录刷入数据库。
        self._repo.flush()
        horizon_id = f"mfh_{uuid4().hex[:12]}"
        self._repo.add_horizon(
            MarketForecastHorizonModel(
                horizon_id=horizon_id,
                forecast_id=content.forecast_id,
                horizon_key=PATH_FORECAST_HORIZON,
                chain_id=content.chain_id,
                previous_horizon_id=content.previous_horizon_id,
                target_start_date=content.as_of_trade_date,
                target_end_date=content.target_end_date,
                direction=content.direction,
                direction_probability_pct=content.direction_probability_pct,
                status="pending",
                content_json=payload,
            )
        )
        # 判断链事件通过外键引用周期；先刷入周期，避免工作单元乱序插入。
        self._repo.flush()
        self._repo.add_revision(
            MarketForecastRevisionModel(
                revision_id=f"mfr_{uuid4().hex[:12]}",
                forecast_id=content.forecast_id,
                horizon_id=horizon_id,
                chain_id=content.chain_id,
                previous_horizon_id=content.previous_horizon_id,
                action=content.revision_action,
                title=content.revision_title,
                reason=content.revision_reason,
                is_branch_start=content.revision_action == "initiated",
            )
        )

    def resolve(self, as_of_trade_date: date) -> ForecastResolveResponse:
        """结算截至指定交易日已到期的预测周期。

        方向按中性带、规则逐条判定，另记各情景路径误差与风格对结算，口径记为
        ``scenario_path_v1``。行情必须覆盖周期内每个交易日才结算；缺失时保持待结算，
        到期超过 ``DATA_GRACE_TRADE_DAYS`` 个交易日仍缺失则记为 unscorable。
        """
        self._apply_invalidations(as_of_trade_date)
        resolved: list[ForecastOutcomeView] = []
        waiting: list[ForecastWaitingItem] = []
        for horizon in self._repo.list_due_horizons(as_of_trade_date):
            content = horizon.content_json or {}
            primary = str(content["primary_index_code"])
            expected = [
                horizon.target_start_date,
                *self._daily_repo.future_trading_dates(
                    horizon.target_start_date, PATH_FORECAST_DAYS
                ),
            ]
            closes = self._closes_on(primary, expected)
            missing = [day for day, value in zip(expected, closes) if value is None]
            style_closes = self._style_closes(content, expected)
            style_missing = {
                day
                for series in style_closes.values()
                for day, value in zip(expected, series)
                if value is None
            }
            all_missing = sorted(set(missing) | style_missing)
            if all_missing and not self._grace_expired(
                horizon.target_end_date, as_of_trade_date
            ):
                waiting.append(
                    ForecastWaitingItem(
                        horizon_id=horizon.horizon_id,
                        horizon_key=horizon.horizon_key,
                        target_end_date=horizon.target_end_date,
                        missing_dates=all_missing,
                    )
                )
                continue
            outcome, metrics = self._score_horizon(horizon, content, expected, closes, missing)
            resolved_at = utcnow_aware()
            metrics_json = self._outcome_metrics_json(
                outcome,
                metrics,
                path_scores=self._path_scores(content, closes, missing),
                style_scores=self._style_scores(content, style_closes),
            )
            self._repo.add_outcome(
                MarketForecastOutcomeModel(
                    outcome_id=f"mfo_{uuid4().hex[:12]}",
                    horizon_id=horizon.horizon_id,
                    result_status=outcome.result_status,
                    actual_return_pct=outcome.actual_return_pct,
                    max_return_pct=outcome.max_return_pct,
                    min_return_pct=outcome.min_return_pct,
                    max_drawdown_pct=outcome.max_drawdown_pct,
                    relative_return_pct=outcome.relative_return_pct,
                    direction_hit=outcome.direction_hit,
                    brier_score=outcome.brier_score,
                    metrics_json=metrics_json,
                    resolved_at=resolved_at,
                )
            )
            horizon.status = outcome.result_status
            self._db.flush()
            resolved.append(
                self._outcome_view(
                    horizon_id=horizon.horizon_id,
                    horizon_key=horizon.horizon_key,
                    result_status=outcome.result_status,
                    actual_return_pct=outcome.actual_return_pct,
                    max_return_pct=outcome.max_return_pct,
                    min_return_pct=outcome.min_return_pct,
                    max_drawdown_pct=outcome.max_drawdown_pct,
                    relative_return_pct=outcome.relative_return_pct,
                    direction_hit=outcome.direction_hit,
                    brier_score=outcome.brier_score,
                    resolved_at=resolved_at,
                    metrics_json=metrics_json,
                )
            )
        self._repo.commit()
        return ForecastResolveResponse(resolved=resolved, waiting=waiting)

    def _apply_invalidations(self, as_of_trade_date: date) -> None:
        """逐日判定未结束周期的结构化推翻条件，首次成立即把周期标为推翻。

        判定区间为基准日次日至 ``min(as_of, 截止日)``；多条条件组取最早成立的一条。
        全市场特征只在有条件引用时整段计算一次，供全部周期共用。
        """
        horizons = [
            item
            for item in self._repo.list_open_horizons(as_of_trade_date)
            if (item.content_json or {}).get("invalidation_rules")
        ]
        if not horizons:
            return
        parsed = {
            item.horizon_id: [
                StructuredRule.model_validate(rule)
                for rule in item.content_json["invalidation_rules"]
            ]
            for item in horizons
        }
        market_rows = None
        if any(
            condition.feature.source == "market"
            for rules in parsed.values()
            for rule in rules
            for condition in rule.conditions
        ):
            earliest = min(item.target_start_date for item in horizons)
            market_rows = self._features.load_market_rows(
                earliest - timedelta(days=450), as_of_trade_date
            )
        for horizon in horizons:
            window_end = min(as_of_trade_date, horizon.target_end_date)
            first: tuple[date, int, dict[str, float | None]] | None = None
            for index, rule in enumerate(parsed[horizon.horizon_id]):
                days = self._features.evaluate_rule_days(
                    rule,
                    horizon.target_start_date + timedelta(days=1),
                    window_end,
                    market_rows=market_rows,
                )
                hit = next((day for day in days if day.matched), None)
                if hit is not None and (first is None or hit.trade_date < first[0]):
                    first = (hit.trade_date, index, hit.values)
            if first is None:
                continue
            horizon.status = "invalidated"
            horizon.invalidated_on = first[0]
            horizon.invalidation_json = {"rule_index": first[1], "values": first[2]}
        self._db.flush()

    def scorecard(self) -> ForecastScorecardResponse:
        """按结算口径汇总已发布预测的成绩，另按风格对汇总风格判断成绩。"""
        scored = self._repo.list_scored_outcomes()
        style_rows = [
            ScoredStyle(
                pair_key=str(item.get("pair_key")),
                call_hit=item.get("call_hit"),
                call_probability_pct=float(item.get("call_probability_pct") or 0),
                brier_score=item.get("brier_score"),
                multiclass_brier_score=item.get("multiclass_brier_score"),
                climatology_brier_score=item.get("climatology_brier_score"),
                alignment=item.get("alignment"),
                target_start_date=horizon.target_start_date,
                target_end_date=horizon.target_end_date,
            )
            for outcome, horizon in scored
            for item in (outcome.metrics_json or {}).get("style_scores") or []
        ]
        rows = [
            ScoredOutcome(
                caliber=str((outcome.metrics_json or {}).get("resolution_caliber")),
                result_status=outcome.result_status,
                direction_hit=outcome.direction_hit,
                rules_hit=(outcome.metrics_json or {}).get("rules_hit"),
                direction_probability_pct=horizon.direction_probability_pct,
                brier_score=outcome.brier_score,
                multiclass_brier_score=(outcome.metrics_json or {}).get(
                    "multiclass_brier_score"
                ),
                climatology_brier_score=(outcome.metrics_json or {}).get(
                    "climatology_brier_score"
                ),
                target_start_date=horizon.target_start_date,
                target_end_date=horizon.target_end_date,
            )
            for outcome, horizon in scored
        ]
        return ForecastScorecardResponse(
            rows=[ForecastScorecardRow.model_validate(item) for item in summarize_scorecard(rows)],
            neutral_band_pct=NEUTRAL_BAND_PCT,
            current_caliber=PATH_RESOLUTION_CALIBER,
            style_rows=[
                StyleScorecardRow.model_validate(item)
                for item in summarize_style_scorecard(style_rows)
            ],
            style_neutral_band_pct={
                key: pair.neutral_band_pct for key, pair in STYLE_PAIRS.items()
            },
        )

    def _closes_on(self, index_code: str, dates: list[date]) -> list[float | None]:
        """按给定交易日读取收盘价，缺失位置为 None。"""
        if not dates:
            return []
        rows = self._bars.find_by_code_date_range(index_code, dates[0], dates[-1])
        bars = {
            item.trade_date: float(item.close_price)
            for item in rows
            if item.close_price is not None
        }
        return [bars.get(day) for day in dates]

    def _grace_expired(self, target_end_date: date, as_of_trade_date: date) -> bool:
        """到期后是否已超过等待行情的宽限交易日数。"""
        after = self._daily_repo.future_trading_dates(target_end_date, DATA_GRACE_TRADE_DAYS)
        return len(after) == DATA_GRACE_TRADE_DAYS and after[-1] <= as_of_trade_date

    def _score_horizon(
        self,
        horizon: MarketForecastHorizonModel,
        content: dict[str, Any],
        expected: list[date],
        closes: list[float | None],
        missing: list[date],
    ) -> tuple[ForecastOutcomeMetrics, dict[str, float | None]]:
        """计算单个周期的收益指标、规则判定与分数。"""
        empty: dict[str, float | None] = {
            "end_return_pct": None,
            "max_return_pct": None,
            "min_return_pct": None,
            "max_drawdown_pct": None,
            "relative_return_pct": None,
        }
        metrics = (
            dict(empty)
            if missing
            else return_metrics(
                [float(item) for item in closes if item is not None],
                start_index=0,
                horizon_days=len(expected) - 1,
            )
        )
        rules = [
            ResolutionRule(
                metric=str(item["metric"]),
                operator=item["operator"],
                threshold=float(item["threshold"]),
                benchmark_index_code=item.get("benchmark_index_code"),
            )
            for item in content.get("resolution_rules") or []
        ]
        benchmark_codes = {
            rule.benchmark_index_code for rule in rules if rule.metric == "relative_return_pct"
        }
        relative_by_benchmark: dict[str, float | None] = {}
        end_return = metrics.get("end_return_pct")
        for code in sorted(item for item in benchmark_codes if item):
            bench = self._closes_on(code, expected)
            if end_return is None or any(item is None for item in bench) or not bench[0]:
                relative_by_benchmark[code] = None
                continue
            bench_return = (float(bench[-1]) / float(bench[0]) - 1.0) * 100.0  # type: ignore[arg-type]
            relative_by_benchmark[code] = round(end_return - bench_return, 4)
        outcome = resolve_forecast_outcome(
            direction=horizon.direction,
            direction_probability_pct=horizon.direction_probability_pct,
            metrics=metrics,
            rule_results=evaluate_resolution_rules(rules, metrics, relative_by_benchmark, None),
            scenarios=[
                (str(item.get("direction")), float(item.get("probability_pct") or 0))
                for item in content.get("scenarios") or []
            ],
            reference_probability_pct=content.get("reference_base_rate_pct"),
            invalidated=horizon.status == "invalidated",
        )
        return outcome, metrics

    @staticmethod
    def _path_scores(
        content: dict[str, Any], closes: list[float | None], missing: list[date]
    ) -> dict[str, Any] | None:
        """各情景的路径误差；行情缺失时返回空。"""
        if missing:
            return None
        actual = [float(item) for item in closes[1:] if item is not None]
        return score_scenario_paths(
            actual,
            [
                (
                    str(item.get("key")),
                    float(item.get("probability_pct") or 0),
                    [float(point["close"]) for point in item.get("path_points") or []],
                )
                for item in content.get("scenarios") or []
            ],
        )

    def _style_closes(
        self, content: dict[str, Any], expected: list[date]
    ) -> dict[str, list[float | None]]:
        """读取预测中风格对各条腿在周期内的逐日收盘。"""
        codes: list[str] = []
        for view in content.get("style_views") or []:
            pair = STYLE_PAIRS.get(str(view.get("pair_key")))
            if pair is None:
                continue
            codes.extend([pair.numerator_code, pair.denominator_code])
        return {code: self._closes_on(code, expected) for code in dict.fromkeys(codes)}

    @staticmethod
    def _style_scores(
        content: dict[str, Any], style_closes: dict[str, list[float | None]]
    ) -> list[dict[str, Any]] | None:
        """按 ``style_pair_v1`` 结算各风格对判断，并标注两轴是否一致。

        任一条腿在周期内有缺失日时该轴不可计分（``call_hit`` 为空）。
        """
        views = content.get("style_views") or []
        if not views:
            return None
        alignment = style_axes_alignment(
            {str(item.get("pair_key")): str(item.get("call")) for item in views}
        )
        result: list[dict[str, Any]] = []
        for view in views:
            pair = STYLE_PAIRS.get(str(view.get("pair_key")))
            if pair is None:
                continue
            nums = style_closes.get(pair.numerator_code) or []
            dens = style_closes.get(pair.denominator_code) or []
            complete = bool(nums) and all(item is not None for item in [*nums, *dens])
            scored = score_style_view(
                pair_key=pair.key,
                probabilities=view.get("probabilities") or {},
                call=str(view.get("call")),
                call_probability_pct=float(view.get("call_probability_pct") or 0),
                reference_probability_pct=view.get("reference_base_rate_pct"),
                change_pct=style_ratio_change_pct(nums, dens) if complete else None,
            )
            result.append({**scored, "alignment": alignment})
        return result

    @staticmethod
    def _outcome_metrics_json(
        outcome: ForecastOutcomeMetrics,
        metrics: dict[str, float | None],
        *,
        path_scores: dict[str, Any] | None = None,
        style_scores: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """组装写入 ``metrics_json`` 的结算扩展字段。

        口径为 ``scenario_path_v1``；风格对结算另带自己的口径 ``style_pair_v1``。
        """
        return {
            **metrics,
            "resolution_caliber": PATH_RESOLUTION_CALIBER,
            "path_scores": path_scores,
            "style_scores": style_scores,
            "realized_direction": outcome.realized_direction,
            "rules_hit": outcome.rules_hit,
            "rule_results": [
                {
                    "metric": item.metric,
                    "operator": item.operator,
                    "threshold": item.threshold,
                    "benchmark_index_code": item.benchmark_index_code,
                    "value": item.value,
                    "passed": item.passed,
                }
                for item in outcome.rule_results
            ],
            "multiclass_brier_score": outcome.multiclass_brier_score,
            "climatology_brier_score": outcome.climatology_brier_score,
        }

    @staticmethod
    def _outcome_view(*, metrics_json: dict[str, Any], **fields: Any) -> ForecastOutcomeView:
        """结算行转响应。"""
        extra = metrics_json or {}
        return ForecastOutcomeView(
            **fields,
            caliber=str(extra.get("resolution_caliber")),
            realized_direction=extra.get("realized_direction"),
            rules_hit=extra.get("rules_hit"),
            rule_results=extra.get("rule_results") or [],
            multiclass_brier_score=extra.get("multiclass_brier_score"),
            climatology_brier_score=extra.get("climatology_brier_score"),
            path_scores=extra.get("path_scores"),
            style_scores=extra.get("style_scores"),
        )

    def list_forecasts(self, limit: int = 30) -> MarketForecastListResponse:
        """返回预测列表摘要。"""
        return MarketForecastListResponse(
            items=[self._to_summary(item) for item in self._repo.list_runs(limit)]
        )

    def get_forecast(
        self,
        as_of_trade_date: date,
        revision_no: int | None = None,
    ) -> MarketForecastDetail | None:
        """读取预测详情。"""
        row = self._repo.latest_published(as_of_trade_date, revision_no)
        if row is None:
            return None
        content = ScenarioPathForecastContent.model_validate(row.content_json)
        outcomes = [
            self._outcome_view(
                metrics_json=item.metrics_json,
                horizon_id=item.horizon_id,
                horizon_key=PATH_FORECAST_HORIZON,
                result_status=item.result_status,
                actual_return_pct=item.actual_return_pct,
                max_return_pct=item.max_return_pct,
                min_return_pct=item.min_return_pct,
                max_drawdown_pct=item.max_drawdown_pct,
                relative_return_pct=item.relative_return_pct,
                direction_hit=item.direction_hit,
                brier_score=item.brier_score,
                resolved_at=item.resolved_at,
            )
            for item in self._repo.list_outcomes(row.forecast_id)
        ]
        invalidations = [
            ForecastInvalidationView(
                horizon_key=item.horizon_key,
                invalidated_on=item.invalidated_on,
                rule_index=int((item.invalidation_json or {}).get("rule_index", 0)),
                values=(item.invalidation_json or {}).get("values") or {},
            )
            for item in self._repo.list_horizons(row.forecast_id)
            if item.invalidated_on is not None
        ]
        return MarketForecastDetail(
            **self._to_summary(row).model_dump(),
            content=content,
            outcomes=outcomes,
            invalidations=invalidations,
        )

    def path_history(self, as_of_trade_date: date, limit: int = 10) -> ForecastPathHistoryResponse:
        """返回截至指定日期最近若干版已发布情景路径预测，按基准日升序。"""
        rows = self._repo.list_recent_published_horizons(
            PATH_FORECAST_HORIZON, as_of_trade_date, limit * 3
        )
        items: list[ForecastPathHistoryItem] = []
        primary: str | None = None
        for run, horizon in rows:
            parsed = ScenarioPathForecastContent.model_validate(horizon.content_json)
            primary = primary or parsed.primary_index_code
            if parsed.primary_index_code != primary:
                continue
            items.append(
                ForecastPathHistoryItem(
                    forecast_id=run.forecast_id,
                    as_of_trade_date=run.as_of_trade_date,
                    last_close=parsed.last_close,
                    base_scenario_key=parsed.base_scenario_key,
                    scenarios=[
                        {
                            "key": item.key,
                            "label": item.label,
                            "probability_pct": item.probability_pct,
                            "direction": item.direction,
                            "path_points": item.path_points,
                        }
                        for item in parsed.scenarios
                    ],
                )
            )
            if len(items) >= limit:
                break
        items.sort(key=lambda item: item.as_of_trade_date)
        return ForecastPathHistoryResponse(primary_index_code=primary, items=items)

    @staticmethod
    def _sha256_json(payload: Any) -> str:
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    @staticmethod
    def _to_summary(row: MarketForecastRunModel) -> MarketForecastSummary:
        return MarketForecastSummary(
            forecast_id=row.forecast_id,
            as_of_trade_date=row.as_of_trade_date,
            revision_no=row.revision_no,
            status=row.status,
            readiness_status=row.readiness_status,
            verdict_title=row.verdict_title,
            generated_at=row.generated_at,
            published_at=row.published_at,
        )
