"""每日量化研究简报的事实快照生成与不可变发布服务。"""

from __future__ import annotations

import hashlib
import json
import logging
from collections import defaultdict
from datetime import date, datetime, time, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy.orm import Session

from quant_etf_api.domain.market_data.indicators import MACRO_INDICATORS, MARKET_INDICATORS
from quant_etf_api.domain.research.daily_report import (
    SentimentObservation,
    anomaly_score,
    build_sentiment_observations,
    calculate_sentiment,
    classify_anomaly,
    cluster_anomalies,
    is_index_anomaly,
    is_stock_anomaly,
    sentiment_state,
    summarize_anomaly_history,
    summarize_report_trends,
)
from quant_etf_api.domain.research.extreme_indicators import (
    ExtremeIndicatorSpec,
    detect_extremes,
    up_down_streaks,
)
from quant_etf_api.factors.macro_period import macro_available_date, parse_macro_period
from quant_etf_api.infra.db.models.daily_report import MarketDailyReportModel
from quant_etf_api.infra.db.repositories.daily_report import DailyReportRepository
from quant_etf_api.infra.time import CHINA_TZ, now_cn, utcnow_aware
from quant_etf_api.schemas.daily_report import (
    DailyReportAnomalyHistory,
    DailyReportContent,
    DailyReportDetail,
    DailyReportFacts,
    DailyReportListResponse,
    DailyReportSnapshot,
    DailyReportSummary,
    DailyReportTrendsResponse,
    DailyReportWatchItem,
)
from quant_etf_api.services.data_management_service import DataManagementService
from quant_etf_api.services.market_feature_service import MarketFeatureService
from quant_etf_api.services.national_team_service import NationalTeamService

logger = logging.getLogger(__name__)

_CORE_INDEX_CODES = ("000300", "000905", "000852", "000688")
# 申万行业未覆盖报告日时的替代主题池：成长 / 科技与红利 / 防御各五只，按当日涨跌排序后拆分领涨领跌
_THEME_FALLBACK_CODES = (
    "000688",
    "931160",
    "930713",
    "399673",
    "930601",
    "H30269",
    "000015",
    "399998",
    "000932",
    "399965",
)
_THEME_MOVES_LIMIT = 5
_ANOMALY_THEME_CODES = set(_THEME_FALLBACK_CODES)
_BROAD_INDEX_NAMES = {"沪深300", "中证500", "中证1000指数", "上证50"}
_ANOMALY_HISTORY_WINDOW = 20
_EXTREME_INDEX_CODES = ("000001",)
# 1996 年底起才有涨跌停；样本从 2000 年起，避开早期无涨跌停阶段的极端值。
_EXTREME_SAMPLE_START = date(2000, 1, 1)
_EXTREME_FACTOR_REFS: tuple[tuple[str, str, dict[str, Any]], ...] = (
    ("rsi6", "rsi", {"period": 6}),
    ("rsi14", "rsi", {"period": 14}),
    ("kdj_j", "kdj", {"output": "j"}),
    ("bias20", "ma_deviation", {"period": 20}),
    ("bias60", "ma_deviation", {"period": 60}),
    ("bias250", "ma_deviation", {"period": 250}),
    ("volatility20", "volatility", {"period": 20}),
    ("drawdown250", "drawdown", {"period": 250}),
)
_EXTREME_STREAK_KEY = "index.up_down_streak"

# 宏观背景条目：代码 → (标签, 指标上行对 A 股的方向, 受影响板块)。
# 方向 +1 利好、-1 利空、0 取决于语境（只标 mixed，留给解读判断）。
_MACRO_ITEM_DEFINITIONS: dict[str, tuple[str, int, tuple[str, ...]]] = {
    "pmi": ("制造业 PMI", 1, ("周期制造", "内需顺周期")),
    "cpi": ("CPI 同比", 0, ("消费", "农业")),
    "ppi_yoy": ("PPI 同比", 1, ("上游资源", "周期制造")),
    "m1_yoy": ("M1 同比", 1, ("A股整体", "金融")),
    "m2_yoy": ("M2 同比", 0, ("银行", "A股整体")),
    "sf_inc": ("社融增量", 1, ("银行", "内需顺周期")),
    "new_loans": ("新增人民币贷款", 1, ("银行", "地产链")),
    "ip_yoy": ("工业增加值同比", 1, ("周期制造",)),
    "retail_yoy": ("社零同比", 1, ("消费",)),
    "exports_yoy": ("出口同比", 1, ("出口链",)),
    "gdp_yoy": ("GDP 累计同比", 1, ("A股整体",)),
    "us_cpi_yoy": ("美国 CPI 同比", -1, ("成长", "北向资金敏感型")),
    "us_core_cpi_yoy": ("美国核心 CPI 同比", -1, ("成长", "北向资金敏感型")),
    "us_nfp": ("美国非农新增", 0, ("出口链", "成长")),
    "us_unemployment": ("美国失业率", 0, ("出口链", "成长")),
}
_MACRO_STRENGTH_WINDOW = 12

# 隔夜外盘与利率汇率：代码 → (标签, 分组, 变化口径, 上行风险方向, 中性阈值)。
# 变化口径 pct 为涨跌幅 %、bp 为基点、point 为点差；上行风险方向 +1 表示上行偏 risk_on，
# -1 表示上行偏 risk_off；1 日变化绝对值低于阈值记 neutral。
# 海外分组在 D 日存的是 D 日 A 股开盘前最近一个美国收盘（入库前已对齐），无前视。
_OVERSEAS_ITEM_DEFINITIONS: dict[str, tuple[str, str, str, int, float]] = {
    "spx": ("标普 500", "overseas_equity", "pct", 1, 0.3),
    "ixic": ("纳斯达克综指", "overseas_equity", "pct", 1, 0.3),
    "hxc": ("纳斯达克中国金龙", "overseas_equity", "pct", 1, 0.3),
    "vix": ("VIX 波动率", "overseas_equity", "point", -1, 1.0),
    "us2y": ("美国 2 年国债", "us_rates", "bp", -1, 3.0),
    "us10y": ("美国 10 年国债", "us_rates", "bp", -1, 3.0),
    "us_real10y": ("美国 10 年实际利率", "us_rates", "bp", -1, 3.0),
    "dxy": ("美元指数", "fx", "pct", -1, 0.15),
    "usdcnh": ("美元/离岸人民币", "fx", "pct", -1, 0.15),
    "cgb10y": ("中国 10 年国债", "cn_rates", "bp", 0, 3.0),
    "dr007": ("DR007", "cn_rates", "bp", -1, 5.0),
}
_SPREAD_KEY = "cn_us_spread10y"
_CHANGE_UNITS = {"pct": "%", "bp": "bp", "point": "点"}


def _macro_strength(series: list[float]) -> int:
    """本期变化相对近 12 期变化标准差的强度档位（1–3）；样本不足 4 期记 1。"""
    deltas = [b - a for a, b in zip(series, series[1:])][-_MACRO_STRENGTH_WINDOW:]
    if len(deltas) < 4:
        return 1
    mean = sum(deltas) / len(deltas)
    std = (sum((d - mean) ** 2 for d in deltas) / len(deltas)) ** 0.5
    if std == 0:
        return 1
    ratio = abs(deltas[-1]) / std
    return 3 if ratio > 1.5 else 2 if ratio > 0.5 else 1


def _overseas_change(kind: str, current: float, base: float | None) -> float | None:
    """按口径计算变化：pct 为涨跌幅 %，bp 为基点差，point 为点差。"""
    if base is None:
        return None
    if kind == "pct":
        return round((current / base - 1) * 100, 2) if base else None
    if kind == "bp":
        return round((current - base) * 100, 1)
    return round(current - base, 2)


def _overseas_tone(direction: int, change: float | None, threshold: float) -> str:
    """按上行风险方向与中性阈值判定 risk_on / risk_off / neutral。"""
    if direction == 0 or change is None or abs(change) < threshold:
        return "neutral"
    return "risk_on" if direction * change > 0 else "risk_off"


def _extreme_specs() -> tuple[ExtremeIndicatorSpec, ...]:
    """返回日报监测的极端指标清单；因子类指标复用正式因子模板口径。"""
    factor_key = {
        key: MarketFeatureService.feature_key(
            {"source": "factor", "key": template, "params": params}
        )
        for key, template, params in _EXTREME_FACTOR_REFS
    }
    return (
        ExtremeIndicatorSpec("rsi6", "RSI6", factor_key["rsi6"], ""),
        ExtremeIndicatorSpec("rsi14", "RSI14", factor_key["rsi14"], ""),
        ExtremeIndicatorSpec("kdj_j", "KDJ J 值", factor_key["kdj_j"], ""),
        ExtremeIndicatorSpec("bias20", "20 日均线乖离", factor_key["bias20"], "%"),
        ExtremeIndicatorSpec("bias60", "60 日均线乖离", factor_key["bias60"], "%"),
        ExtremeIndicatorSpec("bias250", "250 日均线乖离", factor_key["bias250"], "%"),
        ExtremeIndicatorSpec("volatility20", "20 日年化波动率", factor_key["volatility20"], "%"),
        # 回撤只有向下的极端；贴近高点时大量取 0，高侧分位没有意义。
        ExtremeIndicatorSpec(
            "drawdown250", "250 日回撤", factor_key["drawdown250"], "%", ("low",)
        ),
        ExtremeIndicatorSpec("return_1d", "单日涨跌幅", "index.return_1d", "%"),
        ExtremeIndicatorSpec("return_20d", "20 日涨跌幅", "index.return_20d", "%"),
        ExtremeIndicatorSpec("volume_ratio_20d", "20 日量比", "index.volume_ratio_20d", "倍"),
        ExtremeIndicatorSpec("up_down_streak", "连涨 / 连跌", _EXTREME_STREAK_KEY, "天"),
    )


class DailyReportBlockedError(ValueError):
    """日报事实不满足发布前置条件。"""


class DailyReportService:
    """编排日报事实快照、校验、发布和只读查询。"""

    def __init__(self, db: Session) -> None:
        """初始化服务。

        Args:
            db: SQLAlchemy 会话。
        """
        self._db = db
        self._repo = DailyReportRepository(db)

    def resolve_report_date(self, requested: date | None = None) -> date:
        """解析要生成日报的最近已完成交易日。

        Args:
            requested: 显式指定的交易日；为空时自动选择最近已完成交易日。

        Returns:
            可生成日报的交易日。

        Raises:
            DailyReportBlockedError: 日期非交易日、未来日期或没有可用行情时抛出。
        """
        today = now_cn()
        upper = requested or today.date()
        if upper > today.date():
            raise DailyReportBlockedError("不能为未来日期生成日报")
        latest = self._repo.latest_market_date(upper)
        if latest is None:
            raise DailyReportBlockedError("数据库中没有可用个股行情")
        if latest == today.date() and now_cn().time() < time(15, 30):
            prior = self._repo.trading_dates(latest, 2)
            if len(prior) < 2:
                raise DailyReportBlockedError("当日尚未收盘且没有上一交易日行情")
            latest = prior[-2]
        if requested is not None:
            if latest != requested:
                raise DailyReportBlockedError(f"{requested} 没有完整个股行情")
            if not self._repo.is_trading_date(requested):
                raise DailyReportBlockedError(f"{requested} 不是交易日")
        return latest

    def build_snapshot(self, requested: date | None = None) -> DailyReportSnapshot:
        """构建日报事实快照和供 skill 编辑的草稿骨架。

        Args:
            requested: 可选交易日。

        Returns:
            包含事实、哈希与草稿的只读快照。

        Raises:
            DailyReportBlockedError: 核心行情或交易日历不足时抛出。
        """
        report_date = self.resolve_report_date(requested)
        next_trade_date = self._repo.next_trading_date(report_date)
        if next_trade_date is None:
            raise DailyReportBlockedError("交易日历中缺少下一交易日")

        history_dates = self._repo.trading_dates(report_date, 272)
        if len(history_dates) < 21:
            raise DailyReportBlockedError("历史交易日不足 21 天，无法生成市场快照")
        timeline_dates = history_dates[-6:]
        stock_stats = self._repo.stock_market_daily(history_dates[0], report_date)
        if not stock_stats or stock_stats[-1]["trade_date"] != report_date:
            raise DailyReportBlockedError(f"{report_date} 缺少个股行情")
        limit_map = self._repo.limit_daily(history_dates[0], report_date)
        pcr_map = self._repo.pcr_daily(history_dates[0], report_date)
        index_rows = self._repo.index_daily(
            list(dict.fromkeys(_CORE_INDEX_CODES + _THEME_FALLBACK_CODES)),
            timeline_dates[0],
            report_date,
        )
        index_by_code: dict[str, dict[date, dict[str, Any]]] = defaultdict(dict)
        for row in index_rows:
            index_by_code[str(row["index_code"])][row["trade_date"]] = row
        missing_indices = [
            code
            for code in _CORE_INDEX_CODES
            if report_date not in index_by_code.get(code, {})
        ]
        if missing_indices:
            raise DailyReportBlockedError(
                f"核心指数缺少 {report_date} 行情: {', '.join(missing_indices)}"
            )

        warnings = self._readiness_warnings(report_date)
        main_net = self._main_net(report_date)
        if main_net is None:
            warnings.append(f"{report_date} 缺少资金流向数据，主力净流入为空")
        readiness_status = "partial" if warnings else "ready"
        observations = self._build_sentiment_observations(stock_stats, limit_map, pcr_map)
        sentiment_value = calculate_sentiment(observations, report_date)
        state, state_label = sentiment_state(sentiment_value.score)
        target_stats = stock_stats[-1]
        limit_up, limit_down = limit_map.get(report_date, (0, 0))
        market_snapshot = {
            "trade_date": report_date.isoformat(),
            "indices": [
                self._index_snapshot(code, index_by_code[code], timeline_dates)
                for code in _CORE_INDEX_CODES
            ],
            "turnover_billion": round(float(target_stats["turnover_billion"] or 0), 2),
            "turnover_vs_20d_pct": self._activity_for_date(
                stock_stats, report_date, "turnover_billion"
            ),
            "main_net_inflow_billion": main_net,
            "breadth": {
                "total": int(target_stats["total"]),
                "advances": int(target_stats["advances"]),
                "unchanged": int(target_stats["unchanged"]),
                "declines": int(target_stats["declines"]),
                "advance_ratio_pct": round(
                    int(target_stats["advances"]) / int(target_stats["total"]) * 100, 2
                ),
                "median_change_pct": round(float(target_stats["median_change_pct"] or 0), 3),
                "limit_up": limit_up,
                "limit_down": limit_down,
            },
        }
        timeline = [
            self._timeline_point(
                point,
                index_by_code,
                limit_map,
                pcr_map,
                observations,
            )
            for point in stock_stats
            if point["trade_date"] in timeline_dates
        ]
        market_signals = self._market_signals(report_date)
        if len(market_signals) < 2:
            warnings.append(f"{report_date} 市场指标不足，资金与期权信号不完整")
        structure = self._structure(report_date, index_by_code)
        if structure.get("warning"):
            warnings.append(str(structure["warning"]))
        if warnings:
            readiness_status = "partial"
        stock_anomalies, anomaly_clusters = self._stock_anomalies(
            report_date, timeline_dates, index_by_code
        )
        index_anomalies = self._index_anomalies(report_date, timeline_dates, index_by_code)
        macro_items = self._macro_items(report_date)
        watch_review = self._watch_review(
            report_date, timeline_dates, stock_stats, limit_map, pcr_map
        )
        extreme_indicators, extreme_warnings = self._extreme_indicators(report_date)
        overseas_markets = self._overseas_markets(report_date, history_dates)
        if not overseas_markets:
            warnings.append(f"{report_date} 缺少外盘与利率汇率数据，隔夜外盘块为空")
            readiness_status = "partial"
        if extreme_warnings:
            warnings.extend(extreme_warnings)
            readiness_status = "partial"
        # 份额次一交易日才发布，盘后生成日报时最新观测通常是上一交易日
        previous_trade_date = history_dates[-2]
        etf_flows = NationalTeamService(self._db).daily_snapshot(report_date, previous_trade_date)
        if etf_flows is None:
            # 宽基 ETF 资金是补充信息，缺失只提示、不降级日报
            warnings.append(f"{previous_trade_date} 起缺少宽基 ETF 份额数据，宽基 ETF 资金块为空")
        facts_payload = {
            "report_date": report_date.isoformat(),
            "next_trade_date": next_trade_date.isoformat(),
            "data_cutoff": f"{report_date.isoformat()} 收盘",
            "readiness_status": readiness_status,
            "market_snapshot": market_snapshot,
            "timeline": timeline,
            "sentiment": {
                "score": sentiment_value.score,
                "state": state,
                "state_label": state_label,
                "summary": self._sentiment_summary(sentiment_value),
                "components": self._sentiment_components(sentiment_value),
            },
            "market_signals": market_signals,
            "stock_anomalies": stock_anomalies,
            "index_anomalies": index_anomalies,
            "structure_basis": structure["basis"],
            "industry_leaders": structure["leaders"],
            "industry_laggards": structure["laggards"],
            "style_pairs": self._style_pairs(report_date, index_by_code),
            "macro_items": macro_items,
            "warnings": list(dict.fromkeys(warnings)),
            "watch_review": watch_review,
            "anomaly_clusters": anomaly_clusters,
            "extreme_indicators": extreme_indicators,
            "overseas_markets": overseas_markets,
            "etf_flows": etf_flows,
        }
        facts = DailyReportFacts.model_validate(facts_payload)
        facts_json = facts.model_dump(mode="json")
        fact_hash = _sha256_json(facts_json)
        draft = {
            **facts_json,
            "schema_version": "daily_report_v2",
            "title": "待填写标题",
            "subtitle": "待填写副标题",
            "generated_at": utcnow_aware().isoformat(),
            "executive_summary": "填写当日结论：状态、驱动、边界三句，不超过 180 字。",
            "market_regime": state_label,
            "news_items": [],
            "claim_checks": [],
            "interpretation": [],
            "risks": [],
            "watch_items": [],
            "calendar_items": [],
        }
        return DailyReportSnapshot(
            fact_snapshot_hash=fact_hash,
            facts=facts,
            draft=draft,
        )

    def _extreme_indicators(self, report_date: date) -> tuple[list[dict[str, Any]], list[str]]:
        """判定监测指数在报告日处在历史尾部的技术指标。

        因子类指标经 ``MarketFeatureService`` 用正式因子现算、不落库；
        连涨连跌由指数收盘价现算。

        Args:
            report_date: 报告交易日。

        Returns:
            (极端指标事实, 行情缺失警告)。
        """
        feature_service = MarketFeatureService(self._db)
        refs = [
            {"source": "factor", "key": template, "params": params}
            for _, template, params in _EXTREME_FACTOR_REFS
        ]
        specs = _extreme_specs()
        names = self._repo.index_names(list(_EXTREME_INDEX_CODES))
        items: list[dict[str, Any]] = []
        warnings: list[str] = []
        for code in _EXTREME_INDEX_CODES:
            name = names.get(code, code)
            dates, rows, closes = feature_service.build_feature_series(
                index_code=code,
                start_date=_EXTREME_SAMPLE_START,
                end_date=report_date,
                feature_refs=refs,
                include_market_features=False,
            )
            if not dates or dates[-1] != report_date:
                warnings.append(f"{name}缺少 {report_date} 行情，极端指标未判定")
                continue
            for row, streak in zip(rows, up_down_streaks(closes)):
                row[_EXTREME_STREAK_KEY] = streak
            for reading in detect_extremes(dates, rows, specs, _EXTREME_SAMPLE_START):
                items.append(
                    {
                        "index_code": code,
                        "index_name": name,
                        "key": reading.key,
                        "label": reading.label,
                        "value": reading.value,
                        "display_value": reading.display_value,
                        "side": reading.side,
                        "level": reading.level,
                        "percentile": reading.percentile,
                        "tail_pct": reading.tail_pct,
                        "rank": reading.rank,
                        "sample_days": reading.sample_days,
                        "sample_start": reading.sample_start.isoformat(),
                        "streak_days": reading.streak_days,
                        "previous_date": (
                            reading.previous_date.isoformat() if reading.previous_date else None
                        ),
                    }
                )
        return items, warnings

    def _watch_review(
        self,
        report_date: date,
        timeline_dates: list[date],
        stock_stats: list[dict[str, Any]],
        limit_map: dict[date, tuple[int, int]],
        pcr_map: dict[date, float],
    ) -> list[dict[str, Any]]:
        """用报告日数据判定上一交易日已发布日报的观察项。

        全市场特征直接由快照已加载的数据计算，不重复执行全市场聚合；
        上一份日报再发修订后，本日快照的事实哈希会随之变化。
        """
        if len(timeline_dates) < 2:
            return []
        source_date = timeline_dates[-2]
        previous = self._repo.latest_published(source_date)
        if previous is None:
            return []
        items = [
            DailyReportWatchItem.model_validate(item)
            for item in (previous.content_json or {}).get("watch_items") or []
        ]
        if not items:
            return []
        features = MarketFeatureService(self._db)
        market_rows: dict[date, dict[str, float | None]] | None = None
        if any(
            condition.feature.source == "market"
            for item in items
            for rule in (item.confirm_rule, item.invalidate_rule)
            if rule is not None
            for condition in rule.conditions
        ):
            flows = {
                row["trade_date"]: float(row["main_net_billion"] or 0)
                for row in self._repo.moneyflow_daily(report_date, report_date)
            }
            market_rows = MarketFeatureService.market_feature_rows(
                stock_stats,
                limit_map,
                pcr_map,
                flows,
                self._repo.market_indicators_range(report_date, report_date),
            )

        def judge(rule: Any) -> tuple[bool | None, dict[str, float | None]]:
            if rule is None:
                return None, {}
            days = [
                day
                for day in features.evaluate_rule_days(
                    rule, report_date, report_date, market_rows=market_rows
                )
                if day.trade_date == report_date
            ]
            if not days:
                return None, {}
            return days[0].matched, days[0].values

        result: list[dict[str, Any]] = []
        for item in items:
            if item.confirm_rule is None and item.invalidate_rule is None:
                status = "manual"
                confirm, invalidate, values = None, None, {}
            else:
                confirm, confirm_values = judge(item.confirm_rule)
                invalidate, invalidate_values = judge(item.invalidate_rule)
                values = {**confirm_values, **invalidate_values}
                if confirm and invalidate:
                    status = "both"
                elif confirm:
                    status = "confirmed"
                elif invalidate:
                    status = "invalidated"
                elif confirm is None and invalidate is None:
                    status = "unscorable"
                else:
                    status = "pending"
            result.append(
                {
                    "key": item.key,
                    "label": item.label,
                    "source_report_date": source_date.isoformat(),
                    "status": status,
                    "confirm_matched": confirm,
                    "invalidate_matched": invalidate,
                    "values": {
                        key: (None if value is None else round(float(value), 4))
                        for key, value in values.items()
                    },
                }
            )
        return result

    def validate_content(self, content: DailyReportContent) -> DailyReportFacts:
        """重新生成事实并确认内容中的事实块未被改写。

        Args:
            content: 待发布日报。

        Returns:
            与内容一致的事实块。

        Raises:
            DailyReportBlockedError: 事实过期、不可发布或直接冲突时抛出。
        """
        for item in content.watch_items:
            for rule in (item.confirm_rule, item.invalidate_rule):
                if rule is None:
                    continue
                for condition in rule.conditions:
                    problem = MarketFeatureService.validate_feature_ref(
                        condition.feature.model_dump(mode="json")
                    )
                    if problem:
                        raise DailyReportBlockedError(
                            f"观察项 {item.label} 的条件无法判定：{problem}"
                        )
        expected = self.build_snapshot(content.report_date).facts
        content_payload = content.model_dump(mode="json")
        provided = DailyReportFacts.model_validate(
            {key: content_payload[key] for key in DailyReportFacts.model_fields}
        )
        if expected.model_dump(mode="json") != provided.model_dump(mode="json"):
            raise DailyReportBlockedError(
                "日报事实块与当前数据库快照不一致，请重新运行 daily-report snapshot"
            )
        return expected

    def publish(self, content: DailyReportContent) -> DailyReportDetail:
        """直接发布校验通过的日报，并保留同日历史修订。

        Args:
            content: 完整日报内容。

        Returns:
            已发布日报详情。

        Raises:
            DailyReportBlockedError: 内容不可发布时抛出。
        """
        facts = self.validate_content(content)
        facts_json = facts.model_dump(mode="json")
        content_json = content.model_dump(mode="json")
        content_hash = _sha256_json(content_json)
        existing = self._repo.latest_published(content.report_date)
        if existing is not None and existing.content_hash == content_hash:
            return self._to_detail(existing)

        revision = self._repo.next_revision(content.report_date)
        self._repo.supersede_published(content.report_date)
        row = MarketDailyReportModel(
            report_id=str(uuid4()),
            report_date=content.report_date,
            revision_no=revision,
            status="published",
            title=content.title,
            market_regime=content.market_regime,
            readiness_status=content.readiness_status,
            generator_version="market-daily-report/v1",
            payload_version=content.schema_version,
            generated_at=content.generated_at,
            data_cutoff_at=_close_cutoff_utc(content.report_date),
            content_json=content_json,
            fact_snapshot_json=facts_json,
            fact_snapshot_hash=_sha256_json(facts_json),
            content_hash=content_hash,
        )
        self._repo.add(row)
        try:
            self._repo.flush()
            self._db.commit()
        except Exception:
            self._repo.rollback()
            logger.exception("发布日报失败: report_date=%s", content.report_date)
            raise
        return self._to_detail(row)

    def list_reports(self, limit: int = 30) -> DailyReportListResponse:
        """返回按日期倒序的已发布日报摘要。"""
        return DailyReportListResponse(
            items=[self._to_summary(row) for row in self._repo.list_reports(limit)]
        )

    def get_report(
        self, report_date: date, revision_no: int | None = None
    ) -> DailyReportDetail | None:
        """读取指定交易日的最新发布版本或历史修订。"""
        row = self._repo.latest_published(report_date, revision_no)
        return self._to_detail(row) if row is not None else None

    def trends(self, end_date: date | None = None, days: int = 60) -> DailyReportTrendsResponse:
        """汇总截至 ``end_date`` 最近 ``days`` 个交易日的已发布日报事实块（只读）。

        Args:
            end_date: 截止交易日；为空时取最新已发布日报日。
            days: 回看交易日数。

        Returns:
            跨日视图；没有已发布日报时各列表为空。
        """
        end = end_date or self._repo.latest_published_date()
        if end is None:
            raise LookupError("没有已发布日报")
        window = self._repo.trading_dates(end, days)
        facts = self._repo.published_fact_snapshots(window[0], end) if window else {}
        summary = summarize_report_trends(window, facts)
        return DailyReportTrendsResponse.model_validate(
            {
                "end_date": end,
                "window_trade_days": len(window),
                "covered_reports": sum(1 for day in window if day in facts),
                **summary,
            }
        )

    def list_reports_cli(self, limit: int = 30) -> list[dict[str, Any]]:
        """返回 CLI 可直接序列化的摘要列表。"""
        return [item.model_dump(mode="json") for item in self.list_reports(limit).items]

    def get_report_cli(
        self, report_date: date, revision_no: int | None = None
    ) -> dict[str, Any] | None:
        """返回 CLI 可直接序列化的日报详情。"""
        report = self.get_report(report_date, revision_no)
        return report.model_dump(mode="json") if report is not None else None

    def _readiness_warnings(self, report_date: date) -> list[str]:
        """依据统一健康快照和核心日期覆盖生成降级提示。"""
        overview = DataManagementService(self._db).overview()
        relevant = {
            "trading_calendar",
            "index_daily_bar",
            "stock_daily_close",
            "stock_daily_basic",
            "stock_moneyflow",
            "market_indicator",
            "industry_daily_bar",
            "macro_indicator",
        }
        warnings: list[str] = []
        by_key = {item.dataset_key: item for item in overview.datasets}
        for key in relevant:
            item = by_key.get(key)
            if item is None:
                warnings.append(f"数据健康快照缺少 {key}")
                continue
            if item.health_status == "error":
                warnings.append(f"{item.display_name}健康状态为 error")
            if key in {"index_daily_bar", "stock_daily_close"} and (
                item.latest_date is None or item.latest_date < report_date
            ):
                raise DailyReportBlockedError(f"{item.display_name}未覆盖 {report_date}")
        macro = by_key.get("macro_indicator")
        if macro and macro.health_status not in {"healthy", "warning"}:
            warnings.append("宏观数据不是最近发布状态，报告中仅作背景")
        return list(dict.fromkeys(warnings))

    def _build_sentiment_observations(
        self,
        stats: list[dict[str, Any]],
        limit_map: dict[date, tuple[int, int]],
        pcr_map: dict[date, float],
    ) -> list[SentimentObservation]:
        """把日频原始指标转换成情绪分位口径。"""
        return build_sentiment_observations(stats, limit_map, pcr_map)

    def _activity_for_date(
        self, stats: list[dict[str, Any]], target: date, field: str
    ) -> float:
        """计算目标日相对此前 20 日均值的变化。"""
        index = next((i for i, row in enumerate(stats) if row["trade_date"] == target), -1)
        if index < 20:
            return 0.0
        prior = [float(row[field] or 0) for row in stats[index - 20 : index]]
        avg = sum(prior) / len(prior)
        return round((float(stats[index][field] or 0) / avg - 1) * 100, 2) if avg else 0.0

    def _main_net(self, report_date: date) -> float | None:
        """读取目标日主力净流入；没有资金流向数据时返回 None。"""
        rows = self._repo.moneyflow_daily(report_date, report_date)
        if not rows or rows[0]["main_net_billion"] is None:
            return None
        return round(float(rows[0]["main_net_billion"]), 2)

    def _index_snapshot(
        self,
        code: str,
        rows: dict[date, dict[str, Any]],
        dates: list[date],
    ) -> dict[str, Any]:
        """构造一个指数快照与五日走势。"""
        current = rows[dates[-1]]
        names = self._repo.index_names([code])
        return {
            "code": code,
            "name": names.get(code, code),
            "close": round(float(current["close_price"]), 2),
            "change_pct": round(float(current["change_pct"]), 2),
            "trend": [
                round(float(rows[day]["change_pct"]), 2)
                for day in dates
                if day in rows and rows[day].get("change_pct") is not None
            ],
        }

    def _timeline_point(
        self,
        row: dict[str, Any],
        index_by_code: dict[str, dict[date, dict[str, Any]]],
        limit_map: dict[date, tuple[int, int]],
        pcr_map: dict[date, float],
        observations: list[SentimentObservation],
    ) -> dict[str, Any]:
        """构造连续市场序列中的单日点。"""
        day = row["trade_date"]
        total = int(row["total"] or 0)
        source = next((item for item in observations if item.trade_date == day), None)
        sentiment = (
            calculate_sentiment(observations, day).score if source is not None else 0.0
        )
        return {
            "trade_date": day.isoformat(),
            "label": day.strftime("%m/%d"),
            "advance_ratio_pct": round(int(row["advances"] or 0) / total * 100, 2)
            if total
            else 0.0,
            "turnover_billion": round(float(row["turnover_billion"] or 0), 2),
            "csi300_pct": round(
                float(index_by_code["000300"][day]["change_pct"]), 2
            ),
            "csi1000_pct": round(
                float(index_by_code["000852"][day]["change_pct"]), 2
            ),
            "sentiment_score": sentiment,
        }

    def _market_signals(self, report_date: date) -> list[dict[str, Any]]:
        """根据目标日可用数据构造资金与情绪指标。"""
        signals: list[dict[str, Any]] = []
        flows = self._repo.moneyflow_daily(report_date, report_date)
        if flows:
            value = float(flows[0]["main_net_billion"])
            signals.append(
                {
                    "key": "main-flow",
                    "label": "主力净流入",
                    "value": f"{value:+.2f} 亿元",
                    "delta": "按大单与特大单净额统计",
                    "note": "反映当日主动大额资金方向。",
                    "tone": "positive" if value >= 0 else "negative",
                    "impact": "bullish" if value >= 0 else "bearish",
                    "impact_strength": 2,
                    "affected_sectors": ["A股整体", "高弹性成长"],
                }
            )
        indicators = self._repo.market_indicators_on(report_date)
        pcr = indicators.get("opt_io_pcr_vol")
        if pcr:
            signals.append(
                {
                    "key": "io-pcr",
                    "label": "300 期权 PCR",
                    "value": f"{float(pcr['value']):.3f}",
                    "delta": "看跌/看涨成交量比",
                    "note": "PCR 越低，看涨交易相对越活跃。",
                    "tone": "positive",
                    "impact": "bullish",
                    "impact_strength": 2,
                    "affected_sectors": ["指数期权", "大盘成长"],
                }
            )
        basis = indicators.get("fut_if_basis")
        if basis:
            value = float(basis["value"])
            signals.append(
                {
                    "key": "if-basis",
                    "label": "IF 基差",
                    "value": f"{value:+.2f}%",
                    "delta": "股指期货主力相对现货",
                    "note": "升水通常表示期货风险偏好更强。",
                    "tone": "positive" if value >= 0 else "negative",
                    "impact": "bullish" if value >= 0 else "bearish",
                    "impact_strength": 2,
                    "affected_sectors": ["权重蓝筹", "股指期货"],
                }
            )
        margin = indicators.get("margin_rzye")
        if margin:
            value = float(margin["value"])
            signals.append(
                {
                    "key": "margin",
                    "label": "融资余额",
                    "value": f"{value:,.2f} 亿元",
                    "delta": "交易所两融合计",
                    "note": "反映杠杆资金存量。",
                    "tone": "neutral",
                    "impact": "neutral",
                    "impact_strength": 1,
                    "affected_sectors": ["杠杆资金敏感型"],
                }
            )
        return signals[:4]

    def _stock_anomalies(
        self,
        report_date: date,
        dates: list[date],
        index_by_code: dict[str, dict[date, dict[str, Any]]],
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """筛选个股单日、多日及相对行业异动，并按行业 / 主题聚合过门槛的候选。

        Returns:
            (按异动强度排序的前 6 只, 行业 / 主题聚集)。
        """
        rows = self._repo.stock_rows(dates[0], report_date)
        by_stock: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            by_stock[str(row["stock_code"])].append(row)
        basics = self._repo.stock_basic_on(report_date)
        names = self._repo.stock_names()
        industries = self._repo.latest_industry_by_stock(report_date)
        theme_map: dict[str, list[str]] = defaultdict(list)
        for item in self._repo.latest_index_memberships(report_date):
            if item["index_code"] in _ANOMALY_THEME_CODES and item["name"] not in _BROAD_INDEX_NAMES:
                theme_map[item["stock_code"]].append(str(item["name"]))
        industry_returns = self._target_industry_returns(report_date)
        theme_names = self._repo.index_names(list(_ANOMALY_THEME_CODES))
        theme_returns = {
            theme_names.get(code, code): float(index_by_code[code][report_date]["change_pct"])
            for code in _ANOMALY_THEME_CODES
            if report_date in index_by_code.get(code, {})
        }
        candidates: list[dict[str, Any]] = []
        for code, bars in by_stock.items():
            if code not in basics or names.get(code, "").startswith(("ST", "*ST")):
                continue
            ordered = sorted(bars, key=lambda item: item["trade_date"])
            current = next(
                (item for item in ordered if item["trade_date"] == report_date), None
            )
            if current is None or len(ordered) < 6:
                continue
            base = ordered[-6]
            amount = float(current["amount"] or 0)
            if amount < 50_000:
                continue
            pct_1d = float(current["pct_chg"] or 0)
            current_adj = float(current["close"] or 0) * float(current.get("adj_factor") or 1)
            base_adj = float(base["close"] or 0) * float(base.get("adj_factor") or 1)
            if base_adj <= 0:
                continue
            pct_5d = (current_adj / base_adj - 1) * 100
            industry_code, industry_name = industries.get(code, (None, None))
            themes = sorted(set(theme_map.get(code, [])))[:4]
            reference_name = industry_name or "沪深300"
            reference_pct = float(index_by_code["000300"][report_date]["change_pct"])
            if industry_code and industry_returns.get(industry_code) is not None:
                reference_pct = industry_returns[industry_code]
            elif themes:
                matched_theme = next(
                    (theme for theme in themes if theme in theme_returns), None
                )
                if matched_theme is not None:
                    reference_name = matched_theme
                    reference_pct = theme_returns[matched_theme]
            elif report_date in index_by_code.get("000852", {}):
                reference_name = "中证1000"
                reference_pct = float(index_by_code["000852"][report_date]["change_pct"])
            relative = pct_1d - reference_pct
            if not is_stock_anomaly(pct_1d, pct_5d):
                continue
            label = classify_anomaly(pct_1d, pct_5d, relative)
            candidates.append(
                {
                    "code": code,
                    "name": names.get(code, code),
                    "asset_type": "stock",
                    "industry": industry_name,
                    "themes": themes,
                    "reference_name": reference_name,
                    "reference_change_pct": round(reference_pct, 2),
                    "relative_pct": round(relative, 2),
                    "change_1d_pct": round(pct_1d, 2),
                    "change_5d_pct": round(pct_5d, 2),
                    "volume_ratio": round(float(basics[code]["volume_ratio"] or 0), 2),
                    "turnover_rate_pct": round(
                        float(basics[code]["turnover_rate"] or 0), 2
                    ),
                    "anomaly_label": label,
                    "analysis": (
                        f"{label}：单日 {pct_1d:+.2f}%，五日 {pct_5d:+.2f}%，"
                        f"相对{reference_name} {relative:+.2f}pp。"
                        f"所属行业为{industry_name or '未映射'}，"
                        f"主题为{'、'.join(themes) if themes else '未覆盖'}。"
                    ),
                }
            )
        candidates.sort(
            key=lambda item: anomaly_score(
                item["change_1d_pct"], item["change_5d_pct"], item["relative_pct"]
            ),
            reverse=True,
        )
        return candidates[:6], cluster_anomalies(candidates)

    def _target_industry_returns(self, report_date: date) -> dict[str, float]:
        """读取目标日申万行业涨跌幅。"""
        rows = self._repo.industry_daily(report_date, report_date)
        return {
            str(row["industry_code"]): float(row["change_pct"] or 0)
            for row in rows
        }

    def _industry_moves(
        self, report_date: date, reverse: bool
    ) -> list[dict[str, Any]]:
        """读取并排序目标日行业表现。"""
        rows = self._repo.industry_daily(report_date, report_date)
        rows.sort(key=lambda item: float(item["change_pct"] or 0), reverse=reverse)
        selected = rows[:5]
        start = self._repo.trading_dates(report_date, 6)[0]
        history = self._repo.industry_daily(start, report_date)
        history_map: dict[str, dict[date, float]] = defaultdict(dict)
        for row in history:
            history_map[str(row["industry_code"])][row["trade_date"]] = float(
                row["close_price"] or 0
            )
        result = []
        for row in selected:
            closes = history_map[str(row["industry_code"])]
            dates = sorted(closes)
            five_day = (
                (closes[dates[-1]] / closes[dates[0]] - 1) * 100 if len(dates) >= 6 else 0.0
            )
            result.append(
                {
                    "code": str(row["industry_code"]),
                    "name": str(row["name"]),
                    "change_pct": round(float(row["change_pct"] or 0), 2),
                    "five_day_change_pct": round(five_day, 2),
                    "basis": "industry",
                }
            )
        return result

    def _theme_moves(
        self,
        report_date: date,
        index_by_code: dict[str, dict[date, dict[str, Any]]],
    ) -> dict[str, list[dict[str, Any]]]:
        """以替代主题池的当日涨跌排出领涨与领跌，作为行业数据滞后时的结构口径。

        领涨按涨幅降序、领跌按涨幅升序，各取至多五只；主题池可用指数不足十只时
        先分给领涨一半（向上取整），两边不重复。

        Args:
            report_date: 报告日。
            index_by_code: 指数代码 → 交易日 → 日线行，需含报告日及此前五个交易日。

        Returns:
            ``{"leaders": [...], "laggards": [...]}``，元素含代码、名称、当日与五日涨跌。
        """
        names = self._repo.index_names(list(_THEME_FALLBACK_CODES))
        result = []
        for code in _THEME_FALLBACK_CODES:
            rows = index_by_code.get(code, {})
            if report_date not in rows or len(rows) < 6:
                continue
            dates = sorted(rows)[-6:]
            current = rows[report_date]
            five_day = (
                (float(current["close_price"]) / float(rows[dates[0]]["close_price"]) - 1)
                * 100
            )
            result.append(
                {
                    "code": code,
                    "name": names.get(code, code),
                    "change_pct": round(float(current["change_pct"]), 2),
                    "five_day_change_pct": round(five_day, 2),
                    "basis": "theme_index",
                }
            )
        ranked = sorted(result, key=lambda item: item["change_pct"], reverse=True)
        leader_count = min(_THEME_MOVES_LIMIT, (len(ranked) + 1) // 2)
        laggard_count = min(_THEME_MOVES_LIMIT, len(ranked) - leader_count)
        return {
            "leaders": ranked[:leader_count],
            "laggards": ranked[::-1][:laggard_count],
        }

    def _structure(
        self,
        report_date: date,
        index_by_code: dict[str, dict[date, dict[str, Any]]],
    ) -> dict[str, Any]:
        """根据行业是否覆盖目标日决定行业或主题结构口径。"""
        rows = self._repo.industry_daily(report_date, report_date)
        if rows:
            return {
                "basis": f"申万一级行业 {report_date} 收盘",
                "leaders": self._industry_moves(report_date, True),
                "laggards": self._industry_moves(report_date, False),
                "warning": None,
            }
        theme = self._theme_moves(report_date, index_by_code)
        return {
            "basis": "当日主题指数；申万行业日线尚未覆盖报告日",
            "leaders": theme["leaders"],
            "laggards": theme["laggards"],
            "warning": "申万行业日线未覆盖报告日，行业结构改用同日主题指数",
        }

    def _style_pairs(
        self,
        report_date: date,
        index_by_code: dict[str, dict[date, dict[str, Any]]],
    ) -> list[dict[str, Any]]:
        """计算规模、成长和科技相对红利的同日收益差。"""

        def change(code: str) -> float:
            return round(float(index_by_code[code][report_date]["change_pct"]), 2)

        pairs = [
            ("size", "大盘", "小盘", "000300", "000852"),
            ("growth", "红利", "创业板50", "000015", "399673"),
            ("technology", "红利", "科创50", "000015", "000688"),
        ]
        result = []
        for key, left, right, left_code, right_code in pairs:
            left_value = change(left_code)
            right_value = change(right_code)
            result.append(
                {
                    "key": key,
                    "left_label": left,
                    "right_label": right,
                    "left_return_pct": left_value,
                    "right_return_pct": right_value,
                    "spread_pct": round(abs(right_value - left_value), 2),
                    "leader": "right" if right_value >= left_value else "left",
                }
            )
        return result

    def _index_anomalies(
        self,
        report_date: date,
        timeline_dates: list[date],
        index_by_code: dict[str, dict[date, dict[str, Any]]],
    ) -> list[dict[str, Any]]:
        """从启用的基准指数池中筛选过门槛的指数异动，按异动强度取前 5，可以为空。"""
        codes = [code for code in self._repo.active_benchmark_codes() if code != "000300"]
        if not codes:
            return []
        rows_by_code: dict[str, dict[date, dict[str, Any]]] = defaultdict(dict)
        for row in self._repo.index_daily(codes, timeline_dates[0], report_date):
            rows_by_code[str(row["index_code"])][row["trade_date"]] = row
        names = self._repo.index_names(codes)
        reference = float(index_by_code["000300"][report_date]["change_pct"])
        candidates = []
        for code in codes:
            rows = rows_by_code.get(code, {})
            if report_date not in rows or len(rows) < 6:
                continue
            dates = sorted(rows)[-6:]
            current = rows[report_date]
            if current.get("change_pct") is None or not rows[dates[0]].get("close_price"):
                continue
            day = float(current["change_pct"])
            five = (float(current["close_price"]) / float(rows[dates[0]]["close_price"]) - 1) * 100
            relative = day - reference
            if not is_index_anomaly(day, five, relative):
                continue
            label = classify_anomaly(day, five, relative)
            candidates.append(
                {
                    "code": code,
                    "name": names.get(code, code),
                    "asset_type": "index",
                    "industry": None,
                    "themes": [],
                    "reference_name": "沪深300",
                    "reference_change_pct": round(reference, 2),
                    "relative_pct": round(relative, 2),
                    "change_1d_pct": round(day, 2),
                    "change_5d_pct": round(five, 2),
                    "volume_ratio": None,
                    "turnover_rate_pct": None,
                    "anomaly_label": label,
                    "analysis": (
                        f"{label}：单日 {day:+.2f}%，五日 {five:+.2f}%，"
                        f"相对沪深300 {relative:+.2f}pp。"
                    ),
                }
            )
        candidates.sort(
            key=lambda item: anomaly_score(
                item["change_1d_pct"], item["change_5d_pct"], item["relative_pct"]
            ),
            reverse=True,
        )
        return candidates[:5]

    def _macro_items(self, report_date: date) -> list[dict[str, Any]]:
        """生成截至报告日已发布的最近一期中美宏观背景指标。

        按 ``macro_available_date`` 叠加发布滞后过滤，历史补跑不得看到报告日后才公布的数据。
        影响方向 = 指标上行对 A 股的方向 × 本期变化符号；方向为 0 的指标只标 ``mixed``，
        留给解读结合语境判断。影响强度按本期变化相对近 12 期变化标准差分档。
        """
        rows = self._repo.macro_rows()
        grouped: dict[str, list[tuple[date, dict[str, Any]]]] = defaultdict(list)
        for row in rows:
            code = row.get("indicator_code")
            if code not in _MACRO_ITEM_DEFINITIONS:
                continue
            period = str(row.get("period") or "")
            available = macro_available_date(str(code), period)
            if available is None or available > report_date:
                continue
            period_day = row.get("period_date") or parse_macro_period(period)
            if period_day is None or row.get("value") is None:
                continue
            grouped[str(code)].append((period_day, row))
        result = []
        for code, (label, direction, sectors) in _MACRO_ITEM_DEFINITIONS.items():
            values = [row for _, row in sorted(grouped.get(code, []), key=lambda item: item[0])]
            if not values:
                continue
            latest = values[-1]
            previous = values[-2] if len(values) > 1 else latest
            series = [float(row["value"]) for row in values]
            unit = str(latest.get("unit") or MACRO_INDICATORS[code][1])
            digits = 0 if unit == "亿元" else 1
            # 变化按展示精度计算，避免「2.6 → 2.4 却显示 +0.1」的舍入不一致
            delta = round(series[-1], digits) - round(float(previous["value"]), digits)
            sign = (delta > 0) - (delta < 0)
            if sign == 0:
                impact, tone = "neutral", "neutral"
            elif direction == 0:
                impact, tone = "mixed", "neutral"
            elif direction * sign > 0:
                impact, tone = "bullish", "positive"
            else:
                impact, tone = "bearish", "negative"
            result.append(
                {
                    "key": code,
                    "label": label,
                    "value": f"{series[-1]:,.{digits}f}{unit}",
                    "previous_value": f"{float(previous['value']):,.{digits}f}{unit}",
                    "delta": f"{delta:+,.{digits}f}",
                    "period": str(latest.get("period") or ""),
                    "tone": tone,
                    "impact": impact,
                    "impact_strength": _macro_strength(series),
                    "affected_sectors": list(sectors),
                }
            )
        return result

    def _overseas_markets(
        self, report_date: date, history_dates: list[date]
    ) -> list[dict[str, Any]]:
        """生成报告日可见的隔夜外盘与中美利率汇率读数。

        读 D、D-1、D-5（A 股交易日）三点；D 日缺值的指标省略。另派生中美 10 年利差
        （cgb10y − us10y，bp），利差收窄（下行）记 risk_off。

        Args:
            report_date: 报告交易日。
            history_dates: 截至报告日的 A 股交易日（升序，至少 6 天）。

        Returns:
            外盘与利率汇率事实条目。
        """
        window = history_dates[-6:]
        by_day = self._repo.market_indicators_range(window[0], report_date)
        previous_day = window[-2] if len(window) > 1 else None
        week_day = window[0] if len(window) > 5 else None

        def value_on(day: date | None, code: str) -> float | None:
            if day is None:
                return None
            row = by_day.get(day, {}).get(code)
            if row is None or row.get("value") is None:
                return None
            return float(row["value"])

        items: list[dict[str, Any]] = []
        for code, (label, group, kind, direction, threshold) in _OVERSEAS_ITEM_DEFINITIONS.items():
            current = value_on(report_date, code)
            if current is None:
                continue
            change_1d = _overseas_change(kind, current, value_on(previous_day, code))
            items.append(
                {
                    "key": code,
                    "label": label,
                    "group": group,
                    "value": round(current, 4),
                    "unit": MARKET_INDICATORS[code][1],
                    "change_1d": change_1d,
                    "change_5d": _overseas_change(kind, current, value_on(week_day, code)),
                    "change_unit": _CHANGE_UNITS[kind],
                    "tone": _overseas_tone(direction, change_1d, threshold),
                }
            )

        def spread_on(day: date | None) -> float | None:
            cn, us = value_on(day, "cgb10y"), value_on(day, "us10y")
            return None if cn is None or us is None else (cn - us) * 100

        spread = spread_on(report_date)
        if spread is not None:
            prev_spread, week_spread = spread_on(previous_day), spread_on(week_day)
            change_1d = None if prev_spread is None else round(spread - prev_spread, 1)
            items.append(
                {
                    "key": _SPREAD_KEY,
                    "label": "中美 10 年利差",
                    "group": "spread",
                    "value": round(spread, 1),
                    "unit": "bp",
                    "change_1d": change_1d,
                    "change_5d": None if week_spread is None else round(spread - week_spread, 1),
                    "change_unit": "bp",
                    "tone": _overseas_tone(1, change_1d, 3.0),
                }
            )
        return items

    def _sentiment_summary(self, result: Any) -> str:
        """生成情绪温度的事实性摘要。"""
        _, label = sentiment_state(result.score)
        return (
            f"情绪温度 {result.score:.1f}，处于{label}区间。"
            f"上涨广度分位 {result.breadth_percentile:.1f}，"
            f"中位涨跌分位 {result.median_percentile:.1f}，"
            f"成交活跃度分位 {result.activity_percentile:.1f}。"
        )

    def _sentiment_components(self, result: Any) -> list[dict[str, Any]]:
        """生成五项情绪分项。"""
        return [
            {
                "key": "breadth",
                "label": "上涨家数占比",
                "display_value": f"{result.breadth_percentile:.1f} 分位",
                "percentile": result.breadth_percentile,
                "weight_pct": 30,
                "note": "衡量上涨个股覆盖范围。",
            },
            {
                "key": "median",
                "label": "涨跌中位数",
                "display_value": f"{result.median_percentile:.1f} 分位",
                "percentile": result.median_percentile,
                "weight_pct": 25,
                "note": "衡量典型个股收益。",
            },
            {
                "key": "limit",
                "label": "涨停扩散度",
                "display_value": f"{result.limit_percentile:.1f} 分位",
                "percentile": result.limit_percentile,
                "weight_pct": 20,
                "note": "衡量局部赚钱效应。",
            },
            {
                "key": "activity",
                "label": "成交活跃度",
                "display_value": f"{result.activity_percentile:.1f} 分位",
                "percentile": result.activity_percentile,
                "weight_pct": 15,
                "note": "衡量成交相对近期均值。",
            },
            {
                "key": "pcr",
                "label": "300 期权 PCR",
                "display_value": f"{result.pcr_inverse_percentile:.1f} 分位",
                "percentile": result.pcr_inverse_percentile,
                "weight_pct": 10,
                "note": "PCR 越低对应越高风险偏好。",
            },
        ]

    def _to_summary(self, row: MarketDailyReportModel) -> DailyReportSummary:
        """ORM 行转列表摘要。"""
        return DailyReportSummary(
            report_id=row.report_id,
            report_date=row.report_date,
            revision_no=row.revision_no,
            status=row.status,
            title=row.title,
            market_regime=row.market_regime,
            readiness_status=row.readiness_status,
            published_at=row.published_at,
        )

    def _to_detail(self, row: MarketDailyReportModel) -> DailyReportDetail:
        """ORM 行转详情并重新通过 Pydantic 校验，附带异动累计统计。"""
        content = DailyReportContent.model_validate(row.content_json)
        return DailyReportDetail(
            **self._to_summary(row).model_dump(),
            content=content,
            anomaly_history=self._anomaly_history(content),
        )

    def _anomaly_history(self, content: DailyReportContent) -> list[DailyReportAnomalyHistory]:
        """统计当日个股与指数异动在最近交易日已发布日报中的上榜次数与连续天数。

        只读已发布日报的事实块，不重算历史行情；窗口内缺少日报的交易日不计入覆盖数，
        并会中断连续天数。
        """
        codes = [item.code for item in content.stock_anomalies] + [
            item.code for item in content.index_anomalies
        ]
        if not codes:
            return []
        window = self._repo.trading_dates(content.report_date, _ANOMALY_HISTORY_WINDOW)
        if not window or window[-1] != content.report_date:
            window = [*[day for day in window if day < content.report_date], content.report_date]
        listed = self._repo.published_anomaly_codes(window[0], content.report_date)
        # 查看历史修订时，以该修订自身的上榜名单作为报告日口径。
        listed[content.report_date] = set(codes)
        covered = sum(1 for day in window if day in listed)
        return [
            DailyReportAnomalyHistory(
                code=stat.code,
                window_trade_days=len(window),
                covered_reports=covered,
                appearances=stat.appearances,
                consecutive_days=stat.consecutive_days,
                first_seen_date=stat.first_seen_date,
            )
            for stat in summarize_anomaly_history(codes, window, listed)
        ]


def _sha256_json(payload: dict[str, Any]) -> str:
    """计算稳定 JSON 哈希。"""
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _close_cutoff_utc(report_date: date) -> datetime:
    """将 A 股收盘业务时点转换为 UTC。"""
    local = datetime.combine(report_date, time(15, 0), tzinfo=CHINA_TZ)
    return local.astimezone(timezone.utc)
