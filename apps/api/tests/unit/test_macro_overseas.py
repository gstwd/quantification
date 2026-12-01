"""中美宏观与海外日频数据：A 股可见日对齐、发布滞后、上游归一化、同步编排与看板读取。"""

from __future__ import annotations

import sys
from datetime import date
from types import SimpleNamespace
from unittest import mock

import pandas as pd
import pytest

import quant_etf_api.infra.clients.tushare_market as tushare_market
from quant_etf_api.domain.common.trading_calendar import TradingCalendarUnavailableError
from quant_etf_api.domain.market_data.indicators import (
    MACRO_INDICATOR_CODES,
    MACRO_INDICATORS,
    MARKET_INDICATORS,
    OVERSEAS_GROUPS,
    MarketIndicatorPoint,
)
from quant_etf_api.domain.market_data.overseas import MAX_CARRY_DAYS, align_to_cn_visible_day
from quant_etf_api.factors.catalog import build_default_registry
from quant_etf_api.factors.macro_period import _MONTHLY_RELEASE_DAY, macro_available_date
from quant_etf_api.infra.clients import akshare_macro, overseas_client
from quant_etf_api.infra.clients.akshare_macro import AkShareMacroClient
from quant_etf_api.infra.clients.market_indicator_client import (
    AkShareBondYieldClient,
    TushareMarketIndicatorClient,
)
from quant_etf_api.infra.clients.overseas_client import OverseasMarketClient, UsMacroClient
from quant_etf_api.infra.clients.tushare_market import TushareMacroClient
from quant_etf_api.services.macro_dashboard_service import (
    MacroDashboardService,
    UnknownIndicatorError,
)
from quant_etf_api.services.market_indicator_service import MarketIndicatorService

# 2026-11 的 A 股交易日片段：11-27（周五）、11-30（周一）、12-01（周二）、12-02（周三）
_CN_DAYS = [date(2026, 11, 26), date(2026, 11, 27), date(2026, 11, 30), date(2026, 12, 1)]


def _p(code: str, day: date, value: float) -> MarketIndicatorPoint:
    return MarketIndicatorPoint(code, day, value, "test")


@pytest.fixture(autouse=True)
def _no_throttle(monkeypatch) -> None:
    """关闭 Tushare 实例级节流。"""
    monkeypatch.setattr(tushare_market, "_TUSHARE_MIN_INTERVAL", 0.0)


def _fake_tushare(handlers: dict) -> object:
    """构造替换 sys.modules['tushare'] 的假模块（endpoint → kwargs → DataFrame）。"""

    class _Pro:
        def __getattr__(self, endpoint: str):
            def caller(**kwargs):
                handler = handlers.get(endpoint)
                return handler(**kwargs) if handler else pd.DataFrame()

            return caller

    pro = _Pro()
    return SimpleNamespace(set_token=lambda token: None, pro_api=lambda: pro)


class TestAlignment:
    """海外日期 → A 股可见交易日。"""

    def test_friday_close_visible_monday(self) -> None:
        """美国周五收盘在下一个 A 股交易日可见，当日（周五）看不到。"""
        raw = [_p("spx", date(2026, 11, 26), 1.0), _p("spx", date(2026, 11, 27), 2.0)]
        aligned = {p.trade_date: p.value for p in align_to_cn_visible_day(raw, _CN_DAYS)}
        assert aligned[date(2026, 11, 27)] == 1.0
        assert aligned[date(2026, 11, 30)] == 2.0

    def test_us_holiday_carries_previous_close(self) -> None:
        """美国休市（无新观测）而 A 股开市时，确认有更晚观测后沿用前值。"""
        raw = [
            _p("spx", date(2026, 11, 25), 1.0),
            # 11-26 美国感恩节休市，无观测
            _p("spx", date(2026, 11, 27), 3.0),
        ]
        aligned = {p.trade_date: p.value for p in align_to_cn_visible_day(raw, _CN_DAYS)}
        assert aligned[date(2026, 11, 26)] == 1.0
        assert aligned[date(2026, 11, 27)] == 1.0
        assert aligned[date(2026, 11, 30)] == 3.0

    def test_edge_waits_for_overnight_data(self) -> None:
        """前一晚数据尚未发布时最新交易日不写，避免把旧值永久写成当日值。"""
        raw = [_p("us10y", date(2026, 11, 26), 4.0)]
        days = [date(2026, 11, 26), date(2026, 11, 27), date(2026, 11, 30)]
        aligned = {p.trade_date for p in align_to_cn_visible_day(raw, days)}
        # 11-27 的前一交易日是 11-26，最新观测 11-26 ≥ 11-26 → 可写；11-30 需要 11-27 的观测
        assert aligned == {date(2026, 11, 27)}

    def test_long_holiday_keeps_last_overseas_day(self) -> None:
        """A 股长假后首个交易日取假期内最后一个海外观测。"""
        days = [date(2026, 9, 30), date(2026, 10, 8)]
        raw = [_p("usdcnh", date(2026, 10, d), 7.0 + d / 100) for d in (1, 2, 5, 6, 7)]
        aligned = align_to_cn_visible_day(raw, days)
        assert [(p.trade_date, p.value) for p in aligned] == [(date(2026, 10, 8), 7.07)]

    def test_stale_upstream_not_carried(self) -> None:
        """最新观测距交易日超过上限时不输出。"""
        raw = [_p("vix", date(2026, 11, 1), 20.0), _p("vix", date(2026, 12, 20), 21.0)]
        days = [date(2026, 11, 3 + MAX_CARRY_DAYS)]
        assert align_to_cn_visible_day(raw, days) == []


class TestReleaseLag:
    """宏观发布滞后与停摆推迟。"""

    def test_all_monthly_codes_registered(self) -> None:
        """除 LPR 报价日外，全部宏观代码都登记了发布滞后（避免前视）。"""
        unlisted = set(MACRO_INDICATOR_CODES) - set(_MONTHLY_RELEASE_DAY)
        assert unlisted == {"lpr1y", "lpr5y"}

    def test_us_defaults(self) -> None:
        """非农次月 12 日、美国 CPI 次月 17 日可见。"""
        assert macro_available_date("us_nfp", "2026-10-01") == date(2026, 11, 12)
        assert macro_available_date("us_cpi_yoy", "2026-12") == date(2027, 1, 17)

    def test_shutdown_delays(self) -> None:
        """2025 年停摆推迟的期次按实际发布日次日可见。"""
        assert macro_available_date("us_nfp", "2025-09-01") == date(2025, 11, 21)
        assert macro_available_date("us_unemployment", "2025-11") == date(2025, 12, 17)
        assert macro_available_date("us_core_cpi_yoy", "2025-09") == date(2025, 10, 25)
        assert macro_available_date("us_cpi_yoy", "2025-12") == date(2026, 1, 17)

    def test_exports_january_with_february(self) -> None:
        """出口 1 月数据随 2 月一起在 3 月可见。"""
        assert macro_available_date("exports_yoy", "2026-01") == date(2026, 3, 20)
        assert macro_available_date("exports_yoy", "2026-02") == date(2026, 3, 20)
        assert macro_available_date("ip_yoy", "2026-03") == date(2026, 4, 20)

    def test_quarterly_gdp(self) -> None:
        """季度 GDP 参考期记季末月，次月 20 日可见。"""
        assert macro_available_date("gdp_yoy", "2026-09") == date(2026, 10, 20)


class TestTushareClients:
    """Tushare 新接口归一化。"""

    def test_ppi_gdp_and_social_financing(self, monkeypatch) -> None:
        """cn_ppi / cn_gdp / sf_month（存量 + 增量）。"""
        fake = _fake_tushare(
            {
                "cn_ppi": lambda **kw: pd.DataFrame({"month": ["202610"], "ppi_yoy": [-1.9]}),
                "cn_gdp": lambda **kw: pd.DataFrame({"quarter": ["2026Q3"], "gdp_yoy": [4.6]}),
                "sf_month": lambda **kw: pd.DataFrame(
                    {"month": ["202610"], "inc_month": [8178.0], "stk_endval": [437.71]}
                ),
            }
        )
        monkeypatch.setitem(sys.modules, "tushare", fake)
        client = TushareMacroClient(token="t")
        ppi = client.fetch_ppi()
        gdp = client.fetch_gdp()
        sf = {r.indicator_code: r for r in client.fetch_social_financing()}
        assert (ppi[0].indicator_code, ppi[0].period, ppi[0].value) == ("ppi_yoy", "2026-10", -1.9)
        assert (gdp[0].period, gdp[0].period_date, gdp[0].value) == ("2026-09", "2026-09-01", 4.6)
        assert sf["sf_inc"].value == 8178.0 and sf["sf_inc"].unit == "亿元"
        assert sf["sf_stock"].value == 437.71

    def test_fx_normalizes_session_label_and_synthesizes_dxy(self, monkeypatch) -> None:
        """FXCM 标记日 + 1 为纽约收盘日，丢弃周五 / 周六标记；美元指数按 ICE 公式合成。"""
        quotes = {
            "USDCNH": 7.1,
            "EURUSD": 1.0,
            "USDJPY": 1.0,
            "GBPUSD": 1.0,
            "USDCAD": 1.0,
            "USDSEK": 1.0,
            "USDCHF": 1.0,
        }

        def fx_daily(**kw):
            pair = kw["ts_code"].split(".")[0]
            # 11-22 周日开盘的时段 → 11-23 收盘；11-27 周五标记为休市残余
            return pd.DataFrame(
                {
                    "trade_date": ["20261122", "20261127"],
                    "bid_close": [quotes[pair], 9.9],
                    "ask_close": [quotes[pair], 9.9],
                }
            )

        monkeypatch.setitem(sys.modules, "tushare", _fake_tushare({"fx_daily": fx_daily}))
        points = TushareMarketIndicatorClient(token="t").fetch_fx(
            date(2026, 11, 20), date(2026, 11, 30)
        )
        by_code = {(p.indicator_code, p.trade_date): p.value for p in points}
        assert by_code == {
            ("usdcnh", date(2026, 11, 23)): pytest.approx(7.1),
            ("dxy", date(2026, 11, 23)): pytest.approx(50.14348112),
        }

    def test_us_yields_and_shibor(self, monkeypatch) -> None:
        """us_tycr / us_trycr 取 2Y、10Y 与实际 10Y；shibor 取隔夜 / 1W / 3M。"""
        fake = _fake_tushare(
            {
                "us_tycr": lambda **kw: pd.DataFrame(
                    {"date": ["20261127"], "y2": [3.5], "y10": [4.0]}
                ),
                "us_trycr": lambda **kw: pd.DataFrame({"date": ["20261127"], "y10": [1.8]}),
                "shibor": lambda **kw: pd.DataFrame(
                    {"date": ["20261127"], "on": [1.3], "1w": [1.4], "3m": [1.6], "1y": [1.7]}
                ),
            }
        )
        monkeypatch.setitem(sys.modules, "tushare", fake)
        client = TushareMarketIndicatorClient(token="t")
        day = date(2026, 11, 27)
        yields = {p.indicator_code: p.value for p in client.fetch_us_yields(day, day)}
        shibor = {p.indicator_code: p.value for p in client.fetch_shibor(day, day)}
        assert yields == {"us2y": 3.5, "us10y": 4.0, "us_real10y": 1.8}
        assert shibor == {"shibor_on": 1.3, "shibor_1w": 1.4, "shibor_3m": 1.6}


class TestAkShareClients:
    """AkShare 新接口归一化（不发网络请求）。"""

    def test_china_monthly_tables(self, monkeypatch) -> None:
        """东方财富月度表：月份文本解析、空值跳过、季度 GDP 取季末月。"""
        monkeypatch.setattr(
            akshare_macro.ak,
            "macro_china_gyzjz",
            lambda: pd.DataFrame(
                {"月份": ["2026年02月份", "2026年03月份"], "同比增长": [None, 5.7]}
            ),
            raising=False,
        )
        monkeypatch.setattr(
            akshare_macro.ak,
            "macro_china_gdp",
            lambda: pd.DataFrame({"季度": ["2026年第1-3季度"], "国内生产总值-同比增长": [4.6]}),
            raising=False,
        )
        client = AkShareMacroClient()
        ip = client.fetch_industrial_production()
        gdp = client.fetch_gdp()
        assert [(r.period, r.value) for r in ip] == [("2026-03", 5.7)]
        assert (gdp[0].indicator_code, gdp[0].period) == ("gdp_yoy", "2026-09")

    def test_cgb2y_and_repo_rates(self, monkeypatch) -> None:
        """bond_zh_us_rate 同时产出 cgb10y / cgb2y；repo_rate_hist 取 FDR001 / FDR007。"""
        import akshare as ak

        monkeypatch.setattr(
            ak,
            "bond_zh_us_rate",
            lambda start_date: pd.DataFrame(
                {"日期": ["2026-11-27"], "中国国债收益率10年": [1.6], "中国国债收益率2年": [1.2]}
            ),
        )
        monkeypatch.setattr(
            ak,
            "repo_rate_hist",
            lambda start_date, end_date: pd.DataFrame(
                {"date": [date(2026, 11, 27)], "FDR001": [1.31], "FDR007": [1.5], "FR007": [1.53]}
            ),
        )
        client = AkShareBondYieldClient()
        day = date(2026, 11, 27)
        bonds = {p.indicator_code: p.value for p in client.fetch_cgb10y(day)}
        repo = {p.indicator_code: p.value for p in client.fetch_repo_rates(day, day)}
        assert bonds == {"cgb10y": 1.6, "cgb2y": 1.2}
        assert repo == {"dr001": 1.31, "dr007": 1.5}


class TestOverseasClients:
    """FRED / CBOE 归一化。"""

    def test_us_macro_from_fred(self) -> None:
        """CPI 按 12 个月前同月算同比；非农取月差并换算万人；失业率取水平。"""
        series = {
            "CPIAUCNS": [(date(2025, 10, 1), 300.0), (date(2026, 10, 1), 309.0)],
            "CPILFENS": [(date(2026, 10, 1), 320.0)],
            "PAYEMS": [(date(2026, 8, 1), 159000.0), (date(2026, 9, 1), 159150.0)],
            "UNRATE": [(date(2026, 9, 1), 4.4)],
        }
        fred = mock.MagicMock()
        fred.fetch_series.side_effect = lambda series_id, start: series[series_id]
        rows = {(r.indicator_code, r.period): r for r in UsMacroClient(fred).fetch_us_macro()}
        assert rows[("us_cpi_yoy", "2026-10")].value == pytest.approx(3.0)
        assert ("us_core_cpi_yoy", "2026-10") not in rows
        assert rows[("us_nfp", "2026-09")].value == pytest.approx(15.0)
        assert rows[("us_unemployment", "2026-09")].unit == "%"
        assert {r.source for r in rows.values()} == {"fred"}

    def test_vix_and_fred_csv(self, monkeypatch) -> None:
        """CBOE 文件日期为 MM/DD/YYYY；FRED 缺失标记 '.' 跳过。"""
        texts = {
            overseas_client._CBOE_VIX_URL: "DATE,OPEN,HIGH,LOW,CLOSE\n11/27/2026,24.9,27.5,23.8,23.81\n",
            overseas_client._FRED_CSV_URL: "observation_date,DFEDTARU\n2026-11-26,.\n2026-11-27,4.00\n",
        }
        monkeypatch.setattr(overseas_client, "_get_text", lambda url, params=None: texts[url])
        client = OverseasMarketClient()
        start = date(2026, 11, 1)
        assert [(p.trade_date, p.value) for p in client.fetch_vix(start)] == [
            (date(2026, 11, 27), 23.81)
        ]
        assert [(p.trade_date, p.value) for p in client.fetch_fed_upper(start)] == [
            (date(2026, 11, 27), 4.0)
        ]


class TestOverseasSync:
    """海外分组同步：对齐后写库，日历缺失时报错。"""

    def _service(self) -> MarketIndicatorService:
        svc = MarketIndicatorService(
            mock.MagicMock(),
            tushare_client=mock.MagicMock(),
            akshare_client=mock.MagicMock(),
            overseas_client=mock.MagicMock(),
        )
        svc._repo = mock.MagicMock()
        svc._repo.upsert.side_effect = lambda points, overwrite: len(list(points))
        svc._repo.latest_dates.return_value = {
            code: date(2026, 11, 26) for code in MARKET_INDICATORS
        }
        return svc

    def test_equity_group_aligned(self, monkeypatch) -> None:
        """美股收盘写到下一个 A 股交易日，且不超过截止交易日。"""
        svc = self._service()
        svc._overseas.fetch_us_indexes.return_value = [
            _p("spx", date(2026, 11, 26), 1.0),
            _p("spx", date(2026, 11, 27), 2.0),
            _p("spx", date(2026, 11, 30), 3.0),
        ]
        svc._overseas.fetch_vix.return_value = []
        monkeypatch.setattr(
            "quant_etf_api.services.market_indicator_service.load_db_trading_days",
            lambda db: set(_CN_DAYS),
        )
        points = svc._fetch("overseas_equity", date(2026, 11, 27), date(2026, 11, 30))
        assert [(p.trade_date, p.value) for p in points] == [
            (date(2026, 11, 27), 1.0),
            (date(2026, 11, 30), 2.0),
        ]

    def test_missing_calendar_raises(self, monkeypatch) -> None:
        """本地交易日历为空时海外分组失败，不按自然日猜测。"""
        svc = self._service()
        monkeypatch.setattr(
            "quant_etf_api.services.market_indicator_service.load_db_trading_days",
            lambda db: None,
        )
        with pytest.raises(TradingCalendarUnavailableError):
            svc._fetch("fx", date(2026, 11, 27), date(2026, 11, 30))

    def test_overseas_groups_registered(self) -> None:
        """海外分组都有历史起点与指标。"""
        groups = {meta[2] for meta in MARKET_INDICATORS.values()}
        assert OVERSEAS_GROUPS <= groups


class TestCatalogAndDashboard:
    """因子目录与看板读取。"""

    def test_macro_series_accepts_all_codes(self) -> None:
        """macro_series 的 code 选项与宏观注册表一致。"""
        template = build_default_registry().get("macro_series")
        assert tuple(template.parameter_schema["code"].choices) == MACRO_INDICATOR_CODES

    def test_dashboard_series(self, monkeypatch) -> None:
        """宏观序列附带发布可见日；市场序列可见日等于交易日；未知代码报错。"""
        macro_row = SimpleNamespace(
            indicator_code="us_nfp",
            period="2026-09",
            period_date=date(2026, 9, 1),
            value=15.0,
            source="fred",
        )
        monkeypatch.setattr(
            "quant_etf_api.services.macro_dashboard_service.MacroIndicatorRepository",
            lambda db: SimpleNamespace(find_by_codes=lambda codes: [macro_row]),
        )
        monkeypatch.setattr(
            "quant_etf_api.services.macro_dashboard_service.MarketIndicatorRepository",
            lambda db: SimpleNamespace(
                find_series=lambda code, start, end: [(date(2026, 11, 30), 7.1)]
            ),
        )
        service = MacroDashboardService(mock.MagicMock())
        result = service.series(["us_nfp", "usdcnh", "us_nfp"], date(2026, 1, 1))
        assert [s.code for s in result] == ["us_nfp", "usdcnh"]
        nfp, cnh = result
        assert nfp.name == MACRO_INDICATORS["us_nfp"][0] and nfp.source == "fred"
        assert nfp.points[0].available_date == date(2026, 10, 12)
        assert cnh.kind == "market" and cnh.points[0].available_date == date(2026, 11, 30)
        with pytest.raises(UnknownIndicatorError):
            service.series(["nope"], date(2026, 1, 1))


def test_quarterly_macro_freshness_relaxed() -> None:
    """季度 GDP 的新鲜度目标比月度宏观多放宽一个季度，其他分区不变。"""
    from quant_etf_api.services.data_management_service import DataManagementService

    target = date(2026, 9, 22)
    relaxed = DataManagementService._partition_expected("macro_indicator", "gdp_yoy", target)
    assert relaxed is not None and relaxed < date(2026, 9, 1)
    assert DataManagementService._partition_expected("macro_indicator", "cpi", target) == target
    assert DataManagementService._partition_expected("market_indicator", "gdp_yoy", target) == target
