"""个人预测与经验卡共用的确定性市场特征。"""

from __future__ import annotations

import bisect
import hashlib
import json
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy.orm import Session

from quant_etf_api.domain.research.daily_report import (
    build_sentiment_observations,
    calculate_sentiment,
)
from quant_etf_api.domain.research.market_experience import (
    ExperienceCondition,
    match_conditions,
)
from quant_etf_api.factors.catalog import get_factor_template_registry
from quant_etf_api.factors.compute import FactorComputeService
from quant_etf_api.infra.db.repositories.daily_report import DailyReportRepository
from quant_etf_api.infra.db.repositories.index_daily_bar import IndexDailyBarRepository
from quant_etf_api.infra.db.repositories.index_valuation import IndexValuationRepository


if TYPE_CHECKING:
    from quant_etf_api.schemas.market_research import StructuredRule

MARKET_FEATURE_KEYS: frozenset[str] = frozenset(
    {
        "sentiment_score",
        "advance_ratio_pct",
        "median_change_pct",
        "turnover_billion",
        "turnover_vs_20d_pct",
        "limit_up",
        "limit_down",
        "main_net_inflow_billion",
        "option_pcr",
        "if_basis",
    }
)
"""``source=market`` 可引用的特征键，与 ``load_market_rows`` 输出一致。"""

INDEX_FEATURE_KEYS: frozenset[str] = frozenset(
    {
        "close",
        "return_1d",
        "return_5d",
        "return_20d",
        "return_60d",
        "volume_ratio_20d",
        "valuation_percentile",
        "rolling_low_distance_252d",
    }
)
"""``source=index`` 可引用的特征键，与 ``_index_features`` 输出一致。"""


@dataclass(frozen=True)
class RuleDay:
    """结构化条件组在单个交易日的判定结果。"""

    trade_date: date
    matched: bool
    values: dict[str, float | None]


class MarketFeatureService:
    """构建市场特征时间序列和当前快照。"""

    def __init__(self, db: Session) -> None:
        """初始化服务。"""
        self._db = db
        self._daily_repo = DailyReportRepository(db)
        self._bar_repo = IndexDailyBarRepository(db)
        self._valuation_repo = IndexValuationRepository(db)
        self._factor_compute = FactorComputeService(db, get_factor_template_registry())

    def build_feature_series(
        self,
        *,
        index_code: str,
        start_date: date,
        end_date: date,
        feature_refs: list[dict[str, Any]],
        include_market_features: bool = True,
    ) -> tuple[list[date], list[dict[str, float | None]], list[float]]:
        """构建经验规则所需的有序特征序列。

        Args:
            index_code: 预测或经验结果对应指数。
            start_date: 目标开始日期（含）。
            end_date: 目标结束日期（含）。
            feature_refs: 条件使用的特征引用，每项包含 source/key/params。
            include_market_features: 是否计算全市场特征。全市场情绪与广度需要逐日聚合全部个股，
                十年区间耗时以分钟计；只用指数与因子特征时传 False。

        Returns:
            (交易日, 特征行, 指数收盘价)。特征行长度与交易日一致。
        """
        warmup_start = start_date - timedelta(days=450)
        dates = self._bar_repo.find_trading_dates(warmup_start, end_date, [index_code])
        target_dates = [item for item in dates if item >= start_date]
        if not dates:
            return [], [], []
        bars = {
            row.trade_date: row
            for row in self._bar_repo.find_by_code_date_range(index_code, warmup_start, end_date)
        }
        closes = [
            float(bars[item].close_price)
            for item in dates
            if item in bars and bars[item].close_price is not None
        ]
        close_dates = [
            item for item in dates if item in bars and bars[item].close_price is not None
        ]
        market = (
            self.load_market_rows(warmup_start, end_date) if include_market_features else {}
        )
        factor_values = self._factor_values(index_code, target_dates, feature_refs)
        valuations = self._valuation_repo.find_range(warmup_start, end_date, [index_code])

        rows: list[dict[str, float | None]] = []
        for trade_date in target_dates:
            row = dict(market.get(trade_date, {}))
            row.update(
                self._index_features(
                    index_code,
                    trade_date,
                    close_dates,
                    closes,
                    bars,
                    valuations,
                )
            )
            for ref, series in factor_values.items():
                row[ref] = series.get(trade_date)
            rows.append(row)
        close_by_date = dict(zip(close_dates, closes))
        target_closes = [close_by_date[item] for item in target_dates if item in close_by_date]
        target_dates_with_close = [item for item in target_dates if item in close_by_date]
        row_by_date = dict(zip(target_dates, rows))
        rows = [row_by_date[item] for item in target_dates_with_close]
        return target_dates_with_close, rows, target_closes

    @staticmethod
    def validate_feature_ref(ref: dict[str, Any]) -> str | None:
        """检查特征引用能否被解析。

        Args:
            ref: 包含 source/key/params 的特征引用。

        Returns:
            不可解析时的原因；可解析时为 None。
        """
        source = str(ref.get("source"))
        key = str(ref.get("key"))
        if source == "market":
            return None if key in MARKET_FEATURE_KEYS else f"未知全市场特征：{key}"
        if source == "index":
            return None if key in INDEX_FEATURE_KEYS else f"未知指数特征：{key}"
        if source == "factor":
            try:
                get_factor_template_registry().resolve_params(key, dict(ref.get("params") or {}))
            except Exception as exc:  # noqa: BLE001 - 注册表对未知模板与非法参数抛出多种异常
                return f"因子 {key} 无法解析：{exc}"
            return None
        return f"未知特征来源：{source}"

    def evaluate_rule_days(
        self,
        rule: StructuredRule,
        start_date: date,
        end_date: date,
        market_rows: dict[date, dict[str, float | None]] | None = None,
    ) -> list[RuleDay]:
        """逐交易日判定结构化条件组。

        只有条件引用全市场特征、且调用方没有传入 ``market_rows`` 时，才查询全市场特征
        （逐日聚合全部个股，耗时较长）。

        Args:
            rule: 条件组。
            start_date: 起始交易日（含）。
            end_date: 截止交易日（含）。
            market_rows: 调用方已算好的全市场特征行（见 ``market_feature_rows``）。

        Returns:
            按日期升序的每日判定结果；指数在区间内没有行情时为空。
        """
        refs = [item.feature.model_dump(mode="json") for item in rule.conditions]
        conditions = [
            ExperienceCondition(
                feature=self.feature_key(ref),
                operator=item.operator,
                threshold=item.threshold,
            )
            for ref, item in zip(refs, rule.conditions)
        ]
        needs_market = any(ref["source"] == "market" for ref in refs)
        dates, rows, _closes = self.build_feature_series(
            index_code=rule.index_code,
            start_date=start_date,
            end_date=end_date,
            feature_refs=refs,
            include_market_features=needs_market and market_rows is None,
        )
        if market_rows is not None:
            rows = [{**market_rows.get(day, {}), **row} for day, row in zip(dates, rows)]
        return [
            RuleDay(
                trade_date=day,
                matched=match_conditions(conditions, rule.logic, row),
                values={item.feature: row.get(item.feature) for item in conditions},
            )
            for day, row in zip(dates, rows)
        ]

    @staticmethod
    def feature_key(ref: dict[str, Any]) -> str:
        """把结构化特征引用转换为稳定键。"""
        source = str(ref["source"])
        key = str(ref["key"])
        params = ref.get("params") or {}
        if not params:
            return f"{source}.{key}"
        normalized = json.dumps(params, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return f"{source}.{key}.{normalized}"

    @staticmethod
    def feature_snapshot_hash(features: dict[str, Any]) -> str:
        """计算特征快照哈希。"""
        encoded = json.dumps(
            features,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def current_snapshot(
        self,
        index_codes: list[str],
        trade_date: date,
        feature_refs: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """构建指定交易日的多指数特征快照。"""
        result: dict[str, Any] = {}
        for code in index_codes:
            dates, rows, _closes = self.build_feature_series(
                index_code=code,
                start_date=trade_date,
                end_date=trade_date,
                feature_refs=feature_refs,
            )
            if dates and dates[-1] == trade_date:
                result[code] = rows[-1]
        return result

    def load_market_rows(
        self, start_date: date, end_date: date
    ) -> dict[date, dict[str, float | None]]:
        """构建全市场情绪、广度和资金特征。"""
        flows = {
            row["trade_date"]: float(row["main_net_billion"] or 0)
            for row in self._daily_repo.moneyflow_daily(start_date, end_date)
        }
        return self.market_feature_rows(
            self._daily_repo.stock_market_daily(start_date, end_date),
            self._daily_repo.limit_daily(start_date, end_date),
            self._daily_repo.pcr_daily(start_date, end_date),
            flows,
            self._daily_repo.market_indicators_range(start_date, end_date),
        )

    @classmethod
    def market_feature_rows(
        cls,
        stats: list[dict[str, Any]],
        limit_map: dict[date, tuple[int, int]],
        pcr_map: dict[date, float],
        flows: dict[date, float],
        indicators: dict[date, dict[str, dict[str, Any]]],
    ) -> dict[date, dict[str, float | None]]:
        """由已加载的全市场日度数据计算全市场特征行。

        日报快照已为同一区间加载了广度、涨跌停与 PCR，可直接传入，避免重复执行耗时的全市场聚合。

        Args:
            stats: ``stock_market_daily`` 输出（按日期升序）。
            limit_map: 交易日 → (涨停数, 跌停数)。
            pcr_map: 交易日 → 期权 PCR。
            flows: 交易日 → 主力净流入（亿元）。
            indicators: ``market_indicators_range`` 输出。

        Returns:
            交易日 → 全市场特征。
        """
        observations = build_sentiment_observations(stats, limit_map, pcr_map)
        observation_dates = {item.trade_date for item in observations}
        observation_date_values = [item.trade_date for item in observations]
        turnovers = [round(float(row["turnover_billion"] or 0), 4) for row in stats]
        result: dict[date, dict[str, float | None]] = {}
        for index, row in enumerate(stats):
            day = row["trade_date"]
            total = int(row["total"] or 0)
            limit_up, limit_down = limit_map.get(day, (0, 0))
            turnover = turnovers[index]
            prior = turnovers[max(0, index - 20) : index]
            prior_avg = sum(prior) / len(prior) if prior else 0.0
            main_net = flows.get(day)
            feature: dict[str, float | None] = {
                "market.advance_ratio_pct": (
                    round(int(row["advances"] or 0) / total * 100, 4) if total else None
                ),
                "market.median_change_pct": float(row["median_change_pct"] or 0),
                "market.turnover_billion": turnover,
                "market.turnover_vs_20d_pct": (
                    round((turnover / prior_avg - 1) * 100, 4) if prior_avg else None
                ),
                "market.limit_up": float(limit_up),
                "market.limit_down": float(limit_down),
                "market.main_net_inflow_billion": (
                    None if main_net is None else round(float(main_net), 4)
                ),
                "market.option_pcr": pcr_map.get(day),
                "market.if_basis": cls._indicator_value(indicators, day, "fut_if_basis"),
                "market.sentiment_score": (
                    calculate_sentiment(
                        observations[: bisect.bisect_right(observation_date_values, day)],
                        day,
                    ).score
                    if day in observation_dates
                    else None
                ),
            }
            result[day] = feature
        return result

    @staticmethod
    def _indicator_value(
        indicators: dict[date, dict[str, dict[str, Any]]],
        target: date,
        code: str,
    ) -> float | None:
        """读取指定市场指标值。"""
        row = indicators.get(target, {}).get(code)
        if row is None or row.get("value") is None:
            return None
        return float(row["value"])

    def _factor_values(
        self,
        index_code: str,
        dates: list[date],
        feature_refs: list[dict[str, Any]],
    ) -> dict[str, dict[date, float | None]]:
        """现算经验规则引用的系统因子。"""
        factor_refs = [item for item in feature_refs if str(item.get("source")) == "factor"]
        if not factor_refs or not dates:
            return {}
        registry = get_factor_template_registry()
        instances_by_key = {}
        for ref in factor_refs:
            key = self.feature_key(ref)
            if key in instances_by_key:
                continue
            instance = registry.resolve_params(str(ref["key"]), dict(ref.get("params") or {}))
            # 因子矩阵以实例 ID 区分结果；同模板的不同参数必须使用各自的特征键，
            # 否则 20 日与 60 日均线会因共用模板 ID 而冲突。
            instances_by_key[key] = replace(instance, instance_id=key)
        matrix = self._factor_compute.compute_matrix(
            list(instances_by_key.values()),
            [index_code],
            sorted(set(dates)),
        )
        result: dict[str, dict[date, float | None]] = {key: {} for key in instances_by_key}
        for trade_date, values in matrix.values.items():
            for key in instances_by_key:
                result[key][trade_date] = values.get((index_code, key))
        return result

    @staticmethod
    def _index_features(
        index_code: str,
        trade_date: date,
        close_dates: list[date],
        closes: list[float],
        bars: dict[date, Any],
        valuations: dict[tuple[str, date], Any],
    ) -> dict[str, float | None]:
        """构建单指数价格、收益和估值特征。"""
        idx = bisect.bisect_right(close_dates, trade_date) - 1
        current = closes[idx] if idx >= 0 and close_dates[idx] == trade_date else None

        def period_return(days: int) -> float | None:
            if idx < days or current is None or closes[idx - days] <= 0:
                return None
            return round((current / closes[idx - days] - 1) * 100, 4)

        bar = bars.get(trade_date)
        valuation = valuations.get((index_code, trade_date))
        low_252 = (
            min(closes[max(0, idx - 251) : idx + 1]) if idx >= 0 and current is not None else None
        )
        rolling_low_distance = (
            round((current / low_252 - 1) * 100, 4)
            if current is not None and low_252 and low_252 > 0
            else None
        )
        volume_ratio = None
        if idx >= 20 and bar is not None and bar.volume is not None:
            prior_volumes = [
                float(bars[item].volume)
                for item in close_dates[idx - 20 : idx]
                if item in bars and bars[item].volume is not None
            ]
            if len(prior_volumes) == 20:
                average = sum(prior_volumes) / len(prior_volumes)
                if average > 0:
                    volume_ratio = round(float(bar.volume) / average, 4)
        return {
            "index.close": current,
            "index.return_1d": period_return(1),
            "index.return_5d": period_return(5),
            "index.return_20d": period_return(20),
            "index.return_60d": period_return(60),
            "index.volume_ratio_20d": volume_ratio,
            "index.valuation_percentile": (
                float(valuation.pe_percentile)
                if valuation is not None and valuation.pe_percentile is not None
                else None
            ),
            "index.rolling_low_distance_252d": rolling_low_distance,
        }
