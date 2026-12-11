"""每日量化研究简报的内容契约、纯计算与发布逻辑测试。"""

from __future__ import annotations

from datetime import date
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from pydantic import ValidationError

from quant_etf_api.domain.research.campaign import check_command_allowed
from quant_etf_api.domain.research.daily_report import (
    SentimentObservation,
    calculate_sentiment,
    classify_anomaly,
    sentiment_state,
    summarize_anomaly_history,
)
from quant_etf_api.infra.db.models.daily_report import MarketDailyReportModel
from quant_etf_api.main import app
from quant_etf_api.schemas.daily_report import DailyReportContent, DailyReportFacts
from quant_etf_api.services.daily_report_service import DailyReportService


def _content_payload() -> dict[str, Any]:
    """构造一份最小可发布的完整日报。"""
    return {
        "schema_version": "daily_report_v1",
        "report_date": "2026-11-27",
        "next_trade_date": "2026-11-30",
        "data_cutoff": "2026-11-27 收盘",
        "readiness_status": "partial",
        "title": "放量扩散",
        "subtitle": "测试副标题",
        "generated_at": "2026-11-28T10:00:00+00:00",
        "executive_summary": "测试摘要",
        "market_regime": "放量扩散",
        "market_snapshot": {
            "trade_date": "2026-11-27",
            "indices": [
                {
                    "code": "000300",
                    "name": "沪深300",
                    "close": 4000.0,
                    "change_pct": 1.0,
                    "trend": [0.1, 0.2, 0.3, 0.4, 1.0],
                }
            ],
            "turnover_billion": 20000.0,
            "turnover_vs_20d_pct": 20.0,
            "main_net_inflow_billion": 100.0,
            "breadth": {
                "total": 5000,
                "advances": 4000,
                "unchanged": 100,
                "declines": 900,
                "advance_ratio_pct": 80.0,
                "median_change_pct": 1.2,
                "limit_up": 100,
                "limit_down": 2,
            },
        },
        "timeline": [
            {
                "trade_date": "2026-11-27",
                "label": "11/27",
                "advance_ratio_pct": 80.0,
                "turnover_billion": 20000.0,
                "csi300_pct": 1.0,
                "csi1000_pct": 2.0,
                "sentiment_score": 88.0,
            }
        ],
        "sentiment": {
            "score": 88.0,
            "state": "boiling",
            "state_label": "沸点",
            "summary": "测试情绪",
            "components": [
                {
                    "key": "breadth",
                    "label": "上涨家数占比",
                    "display_value": "80%",
                    "percentile": 90.0,
                    "weight_pct": 100,
                    "note": "测试",
                }
            ],
        },
        "market_signals": [],
        "stock_anomalies": [],
        "index_anomalies": [],
        "watch_items": [
            {
                "key": "breadth",
                "label": "广度",
                "current_state": "80%",
                "confirm_condition": "高于 55%",
                "invalidate_condition": "低于 45%",
                "affected_sectors": ["A股整体"],
            }
        ],
        "calendar_items": [],
        "structure_basis": "申万一级行业",
        "industry_leaders": [],
        "industry_laggards": [],
        "style_pairs": [],
        "macro_items": [],
        "news_items": [
            {
                "id": "n1",
                "category": "政策",
                "title": "测试新闻",
                "publisher": "官方",
                "source_tier": "official",
                "published_at": "2026-11-27",
                "url": "https://example.com/news",
                "verification": "verified",
                "verification_note": "已核验",
                "excerpt": "测试",
                "impact": "bullish",
                "impact_strength": 2,
                "impact_horizon": "immediate",
                "affected_sectors": ["A股整体"],
            }
        ],
        "claim_checks": [],
        "interpretation": [],
        "risks": [],
        "warnings": [],
    }


class TestDailyReportSchema:
    """验证日报内容契约。"""

    def test_valid_content(self) -> None:
        """完整必填字段可通过校验。"""
        content = DailyReportContent.model_validate(_content_payload())
        assert content.report_date == date(2026, 11, 27)
        assert content.news_items[0].impact_horizon == "immediate"

    def test_rejects_conflicted_claim(self) -> None:
        """直接冲突的结论不得发布。"""
        payload = _content_payload()
        payload["claim_checks"] = [
            {
                "claim": "冲突",
                "status": "conflicted",
                "data_evidence": "数据",
                "news_evidence": "新闻",
                "assessment": "冲突",
            }
        ]
        with pytest.raises(ValidationError, match="conflicted"):
            DailyReportContent.model_validate(payload)

    def test_rejects_invalid_news_url(self) -> None:
        """新闻必须包含有效 http/https 地址。"""
        payload = _content_payload()
        payload["news_items"][0]["url"] = "not-a-url"
        with pytest.raises(ValidationError, match="http/https"):
            DailyReportContent.model_validate(payload)

    def test_readonly_routes_registered(self) -> None:
        """日报只暴露列表与详情 GET 路由。"""
        paths = app.openapi()["paths"]
        assert set(paths["/api/daily-reports"]) == {"get"}
        assert set(paths["/api/daily-reports/{report_date}"]) == {"get"}
        assert set(paths["/api/daily-reports/trends"]) == {"get"}


class TestDailyReportCalculations:
    """验证情绪与异动纯计算。"""

    def test_sentiment_score_and_state(self) -> None:
        """五因子分位能稳定得到沸点。"""
        observations = [
            SentimentObservation(date(2026, 11, 20 + i), i, i - 2, i / 10, i, 1.0 - i / 10)
            for i in range(1, 11)
        ]
        result = calculate_sentiment(observations, date(2026, 11, 30))
        assert result.score > 85
        assert sentiment_state(result.score) == ("boiling", "沸点")

    @pytest.mark.parametrize(
        ("one_day", "five_day", "relative", "expected"),
        [
            (20, 32, 10, "五日加速"),
            (20, -6, 10, "反弹未修复"),
            (-9, -22, -5, "弱势延续"),
            (2, 22, 1, "多日趋势"),
        ],
    )
    def test_anomaly_labels(
        self, one_day: float, five_day: float, relative: float, expected: str
    ) -> None:
        """异动标签按规则分类。"""
        assert classify_anomaly(one_day, five_day, relative) == expected

    def test_campaign_mode_rejects_daily_report(self) -> None:
        """研究战役不能生成或发布日报。"""
        assert check_command_allowed("daily-report", "publish", {}) is not None


class TestDailyReportPublish:
    """验证直接发布与幂等语义。"""

    def test_same_content_is_idempotent(self) -> None:
        """相同内容直接返回现有版本。"""
        content = DailyReportContent.model_validate(_content_payload())
        db = MagicMock()
        service = DailyReportService(db)
        service.validate_content = MagicMock(return_value=DailyReportFacts.model_validate(
            {key: content.model_dump(mode="json")[key] for key in DailyReportFacts.model_fields}
        ))
        existing = MarketDailyReportModel(
            report_id="r1",
            report_date=content.report_date,
            revision_no=1,
            status="published",
            title=content.title,
            market_regime=content.market_regime,
            readiness_status=content.readiness_status,
            generator_version="test",
            payload_version=content.schema_version,
            generated_at=content.generated_at,
            data_cutoff_at=content.generated_at,
            published_at=content.generated_at,
            content_json=content.model_dump(mode="json"),
            fact_snapshot_json={},
            fact_snapshot_hash="f",
            content_hash=service._to_detail(
                MarketDailyReportModel(
                    report_id="tmp",
                    report_date=content.report_date,
                    revision_no=1,
                    status="published",
                    title=content.title,
                    market_regime=content.market_regime,
                    readiness_status=content.readiness_status,
                    generator_version="test",
                    payload_version=content.schema_version,
                    generated_at=content.generated_at,
                    data_cutoff_at=content.generated_at,
                    published_at=content.generated_at,
                    content_json=content.model_dump(mode="json"),
                    fact_snapshot_json={},
                    fact_snapshot_hash="f",
                    content_hash="x",
                )
            ).content.model_dump_json(),
        )
        from quant_etf_api.services.daily_report_service import _sha256_json

        existing.content_hash = _sha256_json(content.model_dump(mode="json"))
        service._repo = MagicMock()
        service._repo.latest_published.return_value = existing
        result = service.publish(content)
        assert result.report_id == "r1"
        service._repo.add.assert_not_called()


def _stock_anomaly(code: str) -> dict[str, Any]:
    """构造最小个股异动条目。"""
    return {
        "code": code,
        "name": code,
        "asset_type": "stock",
        "industry": "电子",
        "themes": [],
        "reference_name": "电子",
        "reference_change_pct": 1.0,
        "relative_pct": 8.0,
        "change_1d_pct": 9.0,
        "change_5d_pct": 12.0,
        "volume_ratio": 1.5,
        "turnover_rate_pct": 6.0,
        "anomaly_label": "趋势强化",
        "analysis": "测试",
    }


class TestAnomalyHistory:
    """验证异动雷达累计上榜次数与连续天数。"""

    def test_streak_breaks_on_missing_report(self) -> None:
        """缺少日报的交易日中断连续天数，但不影响窗口内累计次数。"""
        days = [date(2026, 11, d) for d in (23, 24, 25, 26, 27)]
        listed = {
            days[0]: {"A", "B"},
            days[1]: {"A"},
            # days[2] 没有已发布日报
            days[3]: {"A", "B"},
            days[4]: {"A", "B"},
        }
        stats = summarize_anomaly_history(["A", "B", "C"], days, listed)
        assert [(s.code, s.appearances, s.consecutive_days) for s in stats] == [
            ("A", 4, 2),
            ("B", 3, 2),
            ("C", 0, 0),
        ]
        assert stats[0].first_seen_date == days[0]
        assert stats[2].first_seen_date is None

    def test_detail_attaches_history_from_published_facts(self) -> None:
        """详情读取时按已发布事实块派生统计，报告日以当前修订名单为准。"""
        payload = _content_payload()
        payload["stock_anomalies"] = [_stock_anomaly("000001"), _stock_anomaly("000002")]
        content = DailyReportContent.model_validate(payload)
        days = [date(2026, 11, 25), date(2026, 11, 26), content.report_date]
        service = DailyReportService(MagicMock())
        service._repo = MagicMock()
        service._repo.trading_dates.return_value = days
        service._repo.published_anomaly_codes.return_value = {
            days[0]: {"000001"},
            days[1]: {"000001", "000002"},
            content.report_date: {"999999"},
        }
        row = MarketDailyReportModel(
            report_id="r1",
            report_date=content.report_date,
            revision_no=1,
            status="published",
            title=content.title,
            market_regime=content.market_regime,
            readiness_status=content.readiness_status,
            generator_version="test",
            payload_version=content.schema_version,
            generated_at=content.generated_at,
            data_cutoff_at=content.generated_at,
            published_at=content.generated_at,
            content_json=content.model_dump(mode="json"),
            fact_snapshot_json={},
            fact_snapshot_hash="f",
            content_hash="c",
        )
        detail = service._to_detail(row)
        by_code = {item.code: item for item in detail.anomaly_history}
        assert by_code["000001"].appearances == 3
        assert by_code["000001"].consecutive_days == 3
        assert by_code["000002"].appearances == 2
        assert by_code["000002"].consecutive_days == 2
        assert by_code["000001"].covered_reports == 3
        assert by_code["000001"].window_trade_days == 3


def _rule(key: str, operator: str, threshold: float) -> dict[str, Any]:
    """构造单条件的结构化规则。"""
    return {
        "conditions": [
            {
                "feature": {"source": "market", "key": key},
                "operator": operator,
                "threshold": threshold,
            }
        ]
    }


def _theme_bars(changes: dict[str, float], report_date: date) -> dict[str, dict[date, Any]]:
    """构造替代主题池的六日日线：前五日收盘 100，报告日收盘按当日涨跌推出。"""
    days = [date(2026, 12, d) for d in (4, 7, 8, 9, 10)] + [report_date]
    bars: dict[str, dict[date, Any]] = {}
    for code, change in changes.items():
        rows = {day: {"close_price": 100.0, "change_pct": 0.0} for day in days[:-1]}
        rows[report_date] = {"close_price": 100.0 * (1 + change / 100), "change_pct": change}
        bars[code] = rows
    return bars


class TestThemeStructureFallback:
    """验证申万行业缺失时，替代主题池按当日涨跌拆分领涨与领跌。"""

    def _service(self) -> DailyReportService:
        """构造行业日线缺失、指数名称取代码的服务替身。"""
        service = DailyReportService(MagicMock())
        service._repo = MagicMock()
        service._repo.industry_daily.return_value = []
        service._repo.index_names.side_effect = lambda codes: {code: code for code in codes}
        return service

    def test_leaders_and_laggards_follow_same_day_change(self) -> None:
        """成长主题普跌、防御主题抗跌时，领涨栏是抗跌的防御主题而不是固定的成长篮子。"""
        report_date = date(2026, 12, 11)
        changes = {
            "000688": -2.82,
            "931160": -1.96,
            "930713": -2.44,
            "399673": -1.06,
            "930601": -2.49,
            "H30269": -0.09,
            "000015": -0.27,
            "399998": 0.75,
            "000932": -0.03,
            "399965": -1.57,
        }
        structure = self._service()._structure(report_date, _theme_bars(changes, report_date))
        leaders = [(item["code"], item["change_pct"]) for item in structure["leaders"]]
        laggards = [(item["code"], item["change_pct"]) for item in structure["laggards"]]
        assert leaders == [
            ("399998", 0.75),
            ("000932", -0.03),
            ("H30269", -0.09),
            ("000015", -0.27),
            ("399673", -1.06),
        ]
        assert laggards == [
            ("000688", -2.82),
            ("930601", -2.49),
            ("930713", -2.44),
            ("931160", -1.96),
            ("399965", -1.57),
        ]
        assert structure["leaders"][0]["five_day_change_pct"] == 0.75
        assert structure["warning"] is not None

    def test_partial_pool_splits_without_overlap(self) -> None:
        """可用主题不足十只时领涨先取一半，两栏不重复。"""
        report_date = date(2026, 12, 11)
        changes = {"000688": 1.0, "H30269": -1.0, "399998": 0.5}
        structure = self._service()._structure(report_date, _theme_bars(changes, report_date))
        assert [item["code"] for item in structure["leaders"]] == ["000688", "399998"]
        assert [item["code"] for item in structure["laggards"]] == ["H30269"]


class TestWatchReview:
    """观察项结构化条件与次日回顾。"""

    def test_v1_content_without_new_fields_still_validates(self) -> None:
        """存量 v1 日报没有 watch_review 与结构化条件，仍能通过校验。"""
        content = DailyReportContent.model_validate(_content_payload())
        assert content.schema_version == "daily_report_v1"
        assert content.watch_review == []
        assert content.watch_items[0].confirm_rule is None

    def test_review_judges_previous_report_rules(self) -> None:
        """上一份日报的结构化观察项按报告日特征判定，无规则的记 manual。"""
        from quant_etf_api.services.market_feature_service import RuleDay

        previous_payload = _content_payload()
        previous_payload["watch_items"] = [
            {
                **previous_payload["watch_items"][0],
                "confirm_rule": _rule("advance_ratio_pct", "gt", 55),
                "invalidate_rule": _rule("advance_ratio_pct", "lt", 45),
            },
            {**previous_payload["watch_items"][0], "key": "text-only", "label": "纯文本"},
        ]
        previous = MagicMock()
        previous.content_json = previous_payload
        service = DailyReportService(MagicMock())
        service._repo = MagicMock()
        service._repo.latest_published.return_value = previous
        service._repo.moneyflow_daily.return_value = []
        service._repo.market_indicators_range.return_value = {}
        report_date = date(2026, 11, 30)

        def evaluate(rule: Any, start: date, end: date, market_rows: Any = None) -> list[Any]:
            threshold = rule.conditions[0].threshold
            matched = threshold == 55
            return [RuleDay(report_date, matched, {"market.advance_ratio_pct": 60.0})]

        with patch(
            "quant_etf_api.services.daily_report_service.MarketFeatureService.evaluate_rule_days",
            side_effect=evaluate,
            autospec=False,
        ), patch(
            "quant_etf_api.services.daily_report_service.MarketFeatureService.market_feature_rows",
            return_value={},
        ):
            review = service._watch_review(
                report_date, [date(2026, 11, 27), report_date], [], {}, {}
            )
        assert review[0]["status"] == "confirmed"
        assert review[0]["confirm_matched"] is True
        assert review[0]["invalidate_matched"] is False
        assert review[0]["source_report_date"] == "2026-11-27"
        assert review[1]["status"] == "manual"

    def test_no_previous_report_yields_empty_review(self) -> None:
        """上一交易日没有已发布日报时不生成回顾。"""
        service = DailyReportService(MagicMock())
        service._repo = MagicMock()
        service._repo.latest_published.return_value = None
        assert service._watch_review(
            date(2026, 11, 30), [date(2026, 11, 27), date(2026, 11, 30)], [], {}, {}
        ) == []


class TestMacroItemsAsOf:
    """宏观背景指标按报告日可见性取数。"""

    def test_excludes_periods_published_after_report_date(self) -> None:
        """历史补跑时，报告日之后才公布的月度数据不得进入事实块。"""
        service = DailyReportService(MagicMock())
        service._repo = MagicMock()
        service._repo.macro_rows.return_value = [
            {"indicator_code": "pmi", "period": "2026-09", "period_date": date(2026, 9, 1), "value": 50.1, "unit": "%"},
            {"indicator_code": "pmi", "period": "2026-10", "period_date": date(2026, 10, 1), "value": 49.3, "unit": "%"},
            {"indicator_code": "pmi", "period": "2026-11", "period_date": date(2026, 11, 1), "value": 49.4, "unit": "%"},
        ]
        historical = service._macro_items(date(2026, 11, 23))
        assert historical[0]["period"] == "2026-10"
        assert historical[0]["value"] == "49.3%"
        latest = service._macro_items(date(2026, 12, 1))
        assert latest[0]["period"] == "2026-11"

    def test_direction_mapping_and_us_release_lag(self) -> None:
        """美国 CPI 次月 17 日起可见；上行利空；季度 GDP 不报错；中性指标标 mixed。"""
        service = DailyReportService(MagicMock())
        service._repo = MagicMock()
        service._repo.macro_rows.return_value = [
            {"indicator_code": "us_cpi_yoy", "period": "2026-09", "period_date": date(2026, 9, 1), "value": 3.4, "unit": "%"},
            {"indicator_code": "us_cpi_yoy", "period": "2026-10", "period_date": date(2026, 10, 1), "value": 3.7, "unit": "%"},
            {"indicator_code": "gdp_yoy", "period": "2026-06", "period_date": None, "value": 4.7, "unit": "%"},
            {"indicator_code": "gdp_yoy", "period": "2026-09", "period_date": None, "value": 4.6, "unit": "%"},
            {"indicator_code": "cpi", "period": "2026-09", "period_date": date(2026, 9, 1), "value": 0.9, "unit": "%"},
            {"indicator_code": "cpi", "period": "2026-10", "period_date": date(2026, 10, 1), "value": 0.7, "unit": "%"},
            {"indicator_code": "lpr1y", "period": "2026-10-20", "period_date": None, "value": 3.0, "unit": "%"},
        ]
        before = {item["key"]: item for item in service._macro_items(date(2026, 11, 16))}
        assert before["us_cpi_yoy"]["period"] == "2026-09"
        after = {item["key"]: item for item in service._macro_items(date(2026, 11, 17))}
        assert after["us_cpi_yoy"]["impact"] == "bearish"
        assert after["us_cpi_yoy"]["tone"] == "negative"
        assert after["gdp_yoy"]["period"] == "2026-09"
        assert after["gdp_yoy"]["impact"] == "bearish"
        assert after["cpi"]["impact"] == "mixed"
        assert "lpr1y" not in after

    def test_delta_uses_display_precision(self) -> None:
        """变化按展示精度计算，与前后两期展示值一致。"""
        service = DailyReportService(MagicMock())
        service._repo = MagicMock()
        service._repo.macro_rows.return_value = [
            {"indicator_code": "m1_yoy", "period": "2026-08", "period_date": date(2026, 8, 1), "value": 2.44, "unit": "%"},
            {"indicator_code": "m1_yoy", "period": "2026-09", "period_date": date(2026, 9, 1), "value": 2.56, "unit": "%"},
        ]
        item = service._macro_items(date(2026, 11, 1))[0]
        assert (item["previous_value"], item["value"], item["delta"]) == ("2.4%", "2.6%", "+0.2")


class TestOverseasMarkets:
    """隔夜外盘与利率汇率事实块。"""

    _DAYS = [date(2026, 11, d) for d in (23, 24, 25, 26, 27, 30)]

    def _service(self, by_day: dict[date, dict[str, float]]) -> DailyReportService:
        service = DailyReportService(MagicMock())
        service._repo = MagicMock()
        service._repo.market_indicators_range.return_value = {
            day: {code: {"value": value} for code, value in values.items()}
            for day, values in by_day.items()
        }
        return service

    def test_changes_tone_and_spread(self) -> None:
        """涨跌幅 / 基点口径、阈值内记 neutral、利差派生。"""
        report_day = self._DAYS[-1]
        service = self._service({
            self._DAYS[0]: {"spx": 7000.0, "us10y": 4.80, "cgb10y": 1.60},
            self._DAYS[-2]: {"spx": 7200.0, "us10y": 4.90, "cgb10y": 1.58, "dxy": 104.0},
            report_day: {"spx": 7272.0, "us10y": 4.92, "cgb10y": 1.56, "dxy": 104.1},
        })
        items = {i["key"]: i for i in service._overseas_markets(report_day, self._DAYS)}
        assert items["spx"]["change_1d"] == 1.0
        assert items["spx"]["change_5d"] == pytest.approx(3.89)
        assert items["spx"]["tone"] == "risk_on"
        assert items["us10y"]["change_unit"] == "bp"
        assert items["us10y"]["change_1d"] == 2.0
        assert items["us10y"]["tone"] == "neutral"
        assert items["dxy"]["tone"] == "neutral"
        assert items["dxy"]["change_5d"] is None
        spread = items["cn_us_spread10y"]
        assert spread["value"] == -336.0
        assert spread["change_1d"] == -4.0
        assert spread["tone"] == "risk_off"
        assert "vix" not in items

    def test_empty_when_no_data(self) -> None:
        """报告日没有任何外盘数据时返回空列表。"""
        service = self._service({})
        assert service._overseas_markets(self._DAYS[-1], self._DAYS) == []

    def test_old_content_without_block_validates(self) -> None:
        """旧报告没有 overseas_markets 仍可通过校验，默认空列表。"""
        payload = _content_payload()
        payload.pop("overseas_markets", None)
        assert DailyReportContent.model_validate(payload).overseas_markets == []


class TestAnomalyRadarV2:
    """异动门槛与行业 / 主题聚集。"""

    def test_thresholds(self) -> None:
        """个股与指数门槛按绝对值判断，平静行情可以没有异动。"""
        from quant_etf_api.domain.research.daily_report import (
            is_index_anomaly,
            is_stock_anomaly,
        )

        assert is_stock_anomaly(-5.0, 1.0)
        assert is_stock_anomaly(1.0, 15.0)
        assert not is_stock_anomaly(4.9, 14.9)
        assert is_index_anomaly(0.5, 1.0, -1.6)
        assert not is_index_anomaly(1.9, 4.9, 1.4)

    def test_clusters_keep_groups_with_three_or_more(self) -> None:
        """行业与主题分别聚合，只保留只数不少于 3 的组。"""
        from quant_etf_api.domain.research.daily_report import cluster_anomalies

        def stock(name: str, industry: str | None, themes: list[str], c1: float) -> dict[str, Any]:
            return {
                "name": name,
                "industry": industry,
                "themes": themes,
                "change_1d_pct": c1,
                "change_5d_pct": c1 * 2,
                "relative_pct": c1 - 1,
            }

        items = [
            stock("A", "电子", ["AI"], 9.0),
            stock("B", "电子", ["AI"], 6.0),
            stock("C", "电子", [], -5.0),
            stock("D", "机械", ["AI"], 7.0),
            stock("E", "机械", [], 5.0),
        ]
        clusters = cluster_anomalies(items)
        assert [(item["dimension"], item["name"], item["count"]) for item in clusters] == [
            ("theme", "AI", 3),
            ("industry", "电子", 3),
        ]
        electronics = clusters[1]
        assert electronics["up_count"] == 2
        assert electronics["down_count"] == 1
        assert electronics["sample_names"] == ["A", "B", "C"]
        assert cluster_anomalies([]) == []


class TestReportTrends:
    """跨日视图汇总。"""

    def test_streak_breaks_on_missing_report_and_counts_reviews(self) -> None:
        """缺报日中断最长连续；观察项回顾按状态计数；只出现一次的不进榜。"""
        from quant_etf_api.domain.research.daily_report import summarize_report_trends

        days = [date(2026, 11, d) for d in (23, 24, 25, 26, 27)]

        def facts(codes: list[str], reviews: list[str] | None = None) -> dict[str, Any]:
            return {
                "sentiment": {"score": 50.0},
                "market_snapshot": {"turnover_billion": 1.0, "breadth": {"advance_ratio_pct": 50.0}},
                "stock_anomalies": [
                    {"code": code, "name": code, "asset_type": "stock", "anomaly_label": "x"}
                    for code in codes
                ],
                "index_anomalies": [],
                "watch_review": [{"status": status} for status in reviews or []],
            }

        result = summarize_report_trends(
            days,
            {
                days[0]: facts(["A", "B"]),
                days[1]: facts(["A"], ["confirmed"]),
                days[3]: facts(["A"], ["pending", "confirmed"]),
                days[4]: facts(["A", "C"]),
            },
        )
        board = {row["code"]: row for row in result["recurring_anomalies"]}
        assert board["A"]["appearances"] == 4
        assert board["A"]["longest_streak"] == 2
        assert "B" not in board and "C" not in board
        assert result["watch_review_counts"] == {"confirmed": 2, "pending": 1}
        assert len(result["daily"]) == 4
