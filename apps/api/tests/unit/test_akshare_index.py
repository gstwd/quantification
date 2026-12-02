"""测试 AkShareIndexClient 指数日线与估值接口。

网络相关测试使用真实 AkShare 调用；降级链与纯逻辑测试使用 mock，避免依赖网络。
执行方式: pytest tests/unit/test_akshare_index.py -v
"""

import time
from datetime import date, timedelta
from unittest.mock import patch

import pandas as pd
import pytest

from quant_etf_api.infra.clients.akshare_index import (
    AkShareIndexClient,
    IndexDailyBar,
    IndexValuation,
    _build_index_bars,
    _calc_percentile,
    incremental_start_date,
    _ohlc_missing_ratio,
)


def _retry_fetch(fn, max_retries: int = 2):
    """上游网络不稳定时的简单重试机制。"""
    for attempt in range(max_retries + 1):
        try:
            return fn()
        except Exception:
            if attempt == max_retries:
                raise
            time.sleep(3)


@pytest.fixture(scope="module")
def client() -> AkShareIndexClient:
    return AkShareIndexClient()


class TestSourceName:
    """source_name 属性。"""

    def test_source_name(self, client: AkShareIndexClient) -> None:
        assert client.source_name == "akshare_index"


class TestCalcPercentile:
    """统一百分位算法纯逻辑测试。"""

    @staticmethod
    def _series(values: list[float]) -> list[tuple]:
        """构造 (date, value) 序列，日期从 2025-01-01 起递增。"""
        from datetime import date, timedelta

        start = date(2025, 1, 1)
        return [(start + timedelta(days=i), v) for i, v in enumerate(values)]

    def test_first_day_neutral(self) -> None:
        """首日无历史可比，返回中性占位 50.0。"""
        data = self._series([3.5])
        assert _calc_percentile(data) == {data[0][0]: 50.0}

    def test_max_reaches_100(self) -> None:
        """单调上升时最高值百分位可达 100。"""
        data = self._series([1.0, 2.0, 3.0, 4.0])
        result = _calc_percentile(data)
        assert result[data[-1][0]] == 100.0

    def test_min_is_0(self) -> None:
        """单调下降时最低值百分位为 0。"""
        data = self._series([4.0, 3.0, 2.0, 1.0])
        result = _calc_percentile(data)
        assert result[data[-1][0]] == 0.0

    def test_ties_max_still_reaches_100(self) -> None:
        """并列最高值也计入自身，最高值百分位仍可达 100。"""
        data = self._series([1.0, 2.0, 2.0])
        result = _calc_percentile(data)
        assert result[data[-1][0]] == 100.0

    def test_expanding_window_no_lookahead(self) -> None:
        """百分位只使用截至当日的数据，不使用未来数据。"""
        data = self._series([1.0, 3.0, 2.0])
        result = _calc_percentile(data)
        # 第 3 日值 2.0：样本为 [1,3,2]，rank=1 → 1/2*100 = 50
        assert result[data[2][0]] == 50.0

    def test_fractional_percentile(self) -> None:
        """非极值返回保留两位小数的百分位。"""
        data = self._series([2.0, 4.0, 1.0, 3.0])
        result = _calc_percentile(data)
        # 值 3.0（第 4 日）：样本 [2,4,1,3]，rank=2 → 2/3*100 = 66.67
        assert result[data[3][0]] == 66.67


class TestIndexDaily:
    """指数日线数据拉取。"""

    @pytest.mark.parametrize("index_code", ["000300", "000016", "399001"])
    def test_fetch_returns_data(self, client: AkShareIndexClient, index_code: str) -> None:
        """验证主流指数能正常拉取日线数据。"""
        bars = _retry_fetch(lambda: client.fetch_index_daily(index_code))
        assert len(bars) > 0, f"指数 {index_code} 应返回日线数据"
        latest = bars[-1]
        assert isinstance(latest, IndexDailyBar)
        assert latest.close_price > 0
        assert latest.trade_date is not None

    def test_fetch_with_date_range(self, client: AkShareIndexClient) -> None:
        """验证日期过滤功能。"""
        bars = _retry_fetch(
            lambda: client.fetch_index_daily("000300", start_date="20260101", end_date="20260331")
        )
        if len(bars) > 0:
            assert str(bars[0].trade_date) >= "2026-01-01"
            assert str(bars[-1].trade_date) <= "2026-03-31"

    def test_fetch_index_daily_since(self, client: AkShareIndexClient) -> None:
        """增量拉取带缓冲窗口，since 之后的 bar 涨跌幅可算。"""
        since = date(2026, 1, 5)
        bars = _retry_fetch(lambda: client.fetch_index_daily_since("000300", since))
        assert len(bars) > 0
        assert bars[0].trade_date >= incremental_start_date(since)
        assert bars[-1].trade_date >= since
        # 缓冲窗口保证 since 之后每根 bar 都有前收盘
        for b in bars:
            if b.trade_date > since:
                assert b.prev_close_price is not None

    def test_prev_close_and_change_pct_populated(self, client: AkShareIndexClient) -> None:
        """验证 prev_close_price 和 change_pct 字段被正确填充。"""
        bars = _retry_fetch(lambda: client.fetch_index_daily("000300"))
        assert len(bars) > 1, "应返回多条日线数据"
        # 第一根 bar 无前收盘，应为 None
        assert bars[0].prev_close_price is None
        assert bars[0].change_pct is None
        # 第二根 bar 应有前收盘和涨跌幅
        assert bars[1].prev_close_price is not None
        assert bars[1].prev_close_price > 0
        assert bars[1].change_pct is not None

    def test_sina_covers_shenzhen(self, client: AkShareIndexClient) -> None:
        """新浪源兜底覆盖深证指数（中证官网不支持 399xxx）。"""
        bars = _retry_fetch(
            lambda: client._fetch_index_daily_sina("399001", "20260101", "20260331")
        )
        assert len(bars) > 0
        assert bars[0].trade_date >= date(2026, 1, 1)
        assert bars[-1].trade_date <= date(2026, 3, 31)

    def test_zh_a_hist_general(self, client: AkShareIndexClient) -> None:
        """东方财富通用接口接受纯指数代码。"""
        try:
            bars = _retry_fetch(
                lambda: client._fetch_index_daily_zh_a_hist("000016", "20260101", "20260331")
            )
        except Exception:
            pytest.skip("东方财富接口在当前网络环境不可用")
        assert len(bars) > 0
        assert bars[0].trade_date >= date(2026, 1, 1)


class TestBuildIndexBars:
    """共享 DataFrame→Bar 转换助手（纯逻辑，无需网络）。"""

    def test_mapping_and_pct(self) -> None:
        """列名映射、日期解析与涨跌幅计算正确。"""
        df = pd.DataFrame(
            {
                "date": ["2026-01-05", "2026-01-06", "2026-01-07"],
                "open": [100.0, 101.0, 102.0],
                "close": [101.0, 102.0, 101.5],
                "high": [102.0, 103.0, 103.0],
                "low": [99.0, 100.0, 100.5],
                "volume": [1000, 1100, 1200],
            }
        )
        bars = _build_index_bars(df, "date", "open", "close", "high", "low", volume_col="volume")
        assert len(bars) == 3
        assert bars[0].trade_date == date(2026, 1, 5)
        assert bars[0].prev_close_price is None
        assert bars[0].change_pct is None
        assert bars[1].prev_close_price == 101.0
        assert bars[1].change_pct == round((102.0 - 101.0) / 101.0 * 100, 4)
        # 无成交额列 → 补 0；成交量按列名映射
        assert bars[0].turnover == 0.0
        assert bars[0].volume == 1000.0

    def test_local_date_filter(self) -> None:
        """本地日期过滤（新浪等无服务端过滤的源使用）。"""
        df = pd.DataFrame(
            {
                "date": ["2026-01-05", "2026-01-06", "2026-01-07"],
                "open": [1.0, 2.0, 3.0],
                "close": [1.0, 2.0, 3.0],
                "high": [1.0, 2.0, 3.0],
                "low": [1.0, 2.0, 3.0],
            }
        )
        bars = _build_index_bars(
            df,
            "date",
            "open",
            "close",
            "high",
            "low",
            start_date="20260106",
            end_date="20260106",
        )
        assert len(bars) == 1
        assert bars[0].trade_date == date(2026, 1, 6)

    def test_empty_df(self) -> None:
        """空 DataFrame 返回空列表。"""
        bars = _build_index_bars(pd.DataFrame(), "date", "open", "close", "high", "low")
        assert bars == []

    def test_volume_and_amount_scale(self) -> None:
        """换算系数分别作用于成交量与成交额，缺失值补 0 后不受影响。"""
        df = pd.DataFrame(
            {
                "date": ["2026-01-05", "2026-01-06"],
                "open": [1.0, 2.0],
                "close": [1.0, 2.0],
                "high": [1.0, 2.0],
                "low": [1.0, 2.0],
                "volume": [12345600.0, None],
                "amount": [3.5, None],
            }
        )
        bars = _build_index_bars(
            df,
            "date",
            "open",
            "close",
            "high",
            "low",
            volume_col="volume",
            amount_col="amount",
            volume_scale=0.01,
            amount_scale=1e8,
        )
        assert bars[0].volume == pytest.approx(123456.0)
        assert bars[0].turnover == pytest.approx(3.5e8)
        assert bars[1].volume == 0.0
        assert bars[1].turnover == 0.0


# 沪深300 2026-09-15 的 tushare 口径：成交量 142,718,095 手，成交额约 3947.76 亿元
_HS300_LOTS = 142_718_095.0
_HS300_YUAN = 394_776_000_000.0


class TestEndpointUnitNormalization:
    """各 AkShare 接口的成交量/成交额按实测单位归一化为手、元（mock 上游，无需网络）。"""

    _MODULE = "quant_etf_api.infra.clients.akshare_index.ak"

    def test_tx_amount_column_is_volume_in_lots(self, client: AkShareIndexClient) -> None:
        """腾讯源 amount 列实为成交量（手），映射到 volume，成交额补 0。"""
        df = pd.DataFrame(
            {
                "date": ["2026-09-15"],
                "open": [4473.81],
                "close": [4450.04],
                "high": [4496.96],
                "low": [4444.63],
                "amount": [_HS300_LOTS],
            }
        )
        with patch(f"{self._MODULE}.stock_zh_index_daily_tx", return_value=df):
            bars = client._fetch_index_daily_tx("000300", "20260915", "20260915")
        assert bars[0].volume == pytest.approx(_HS300_LOTS)
        assert bars[0].turnover == 0.0

    def test_csindex_shares_and_yi_yuan(self, client: AkShareIndexClient) -> None:
        """中证官网成交量（股）÷100 为手，成交金额（亿元）×1e8 为元。"""
        df = pd.DataFrame(
            {
                "日期": ["2026-09-15"],
                "开盘": [4473.81],
                "收盘": [4450.04],
                "最高": [4496.96],
                "最低": [4444.63],
                "成交量": [_HS300_LOTS * 100],
                "成交金额": [_HS300_YUAN / 1e8],
            }
        )
        with patch(f"{self._MODULE}.stock_zh_index_hist_csindex", return_value=df):
            bars = client._fetch_index_daily_csi("000300", "20260915", "20260915")
        assert bars[0].volume == pytest.approx(_HS300_LOTS)
        assert bars[0].turnover == pytest.approx(_HS300_YUAN)

    def test_sina_shares_to_lots(self, client: AkShareIndexClient) -> None:
        """新浪成交量（股）÷100 为手，无成交额列补 0。"""
        df = pd.DataFrame(
            {
                "date": ["2026-09-15"],
                "open": [4473.81],
                "close": [4450.04],
                "high": [4496.96],
                "low": [4444.63],
                "volume": [_HS300_LOTS * 100],
            }
        )
        with patch(f"{self._MODULE}.stock_zh_index_daily", return_value=df):
            bars = client._fetch_index_daily_sina("000300", "20260915", "20260915")
        assert bars[0].volume == pytest.approx(_HS300_LOTS)
        assert bars[0].turnover == 0.0


class TestClientOptimizations:
    """第一轮评审优化点的纯逻辑测试。"""

    def test_incremental_start_date(self) -> None:
        """增量缓冲窗口回退 10 个自然日。"""
        assert incremental_start_date(date(2026, 1, 15)) == date(2026, 1, 5)

    def test_call_with_timeout_returns_fast(self, client: AkShareIndexClient) -> None:
        """超时调用在限定时间内返回，不阻塞等待后台线程。"""
        t0 = time.perf_counter()
        with pytest.raises(TimeoutError):
            client._call_with_timeout(lambda: time.sleep(2), timeout=0.3)
        elapsed = time.perf_counter() - t0
        assert elapsed < 1.0


class TestOhlcQualityGate:
    """OHLC 完整性校验（纯逻辑，无需网络）。"""

    @staticmethod
    def _bars(ohlc: list[tuple[float | None, float | None, float | None]]) -> list[IndexDailyBar]:
        """按 (open, high, low) 构造日线列表，收盘固定为 100。"""
        return [
            IndexDailyBar(
                trade_date=date(2026, 1, 1),
                open_price=o,
                close_price=100.0,
                high_price=h,
                low_price=low,
                volume=0.0,
                turnover=0.0,
            )
            for o, h, low in ohlc
        ]

    def test_complete_ratio_zero(self) -> None:
        """OHLC 完整时缺失比例为 0。"""
        bars = self._bars([(100.0, 101.0, 99.0), (101.0, 102.0, 100.0)])
        assert _ohlc_missing_ratio(bars) == 0.0

    def test_partial_missing_ratio(self) -> None:
        """None 与 NaN 都计入缺失，比例按天数计算。"""
        bars = self._bars(
            [
                (100.0, 101.0, 99.0),
                (None, 101.0, 99.0),
                (100.0, float("nan"), 99.0),
                (100.0, 101.0, 99.0),
            ]
        )
        assert _ohlc_missing_ratio(bars) == 0.5

    def test_non_positive_counts_missing(self) -> None:
        """非正值（0/负数）视为缺失。"""
        bars = self._bars([(0.0, 101.0, 99.0)])
        assert _ohlc_missing_ratio(bars) == 1.0

    def test_empty_returns_zero(self) -> None:
        """空列表返回 0，避免除零。"""
        assert _ohlc_missing_ratio([]) == 0.0


class TestFetchDegradation:
    """五级降级链 + OHLC 完整性校验（mock 各源方法，无需网络）。"""

    @staticmethod
    def _complete_bars() -> list[IndexDailyBar]:
        """构造 3 根 OHLC 完整的日线。"""
        start = date(2026, 1, 5)
        return [
            IndexDailyBar(
                trade_date=start + timedelta(days=i),
                open_price=100.0 + i,
                close_price=100.0 + i,
                high_price=101.0 + i,
                low_price=99.0 + i,
                volume=1000.0,
                turnover=0.0,
            )
            for i in range(3)
        ]

    @staticmethod
    def _incomplete_bars() -> list[IndexDailyBar]:
        """构造 OHLC 缺失比例 1/3 的日线（模拟中证官网仅收盘价的区间）。"""
        bars = TestFetchDegradation._complete_bars()
        bars[1] = IndexDailyBar(
            trade_date=bars[1].trade_date,
            open_price=float("nan"),
            close_price=101.0,
            high_price=float("nan"),
            low_price=float("nan"),
            volume=1000.0,
            turnover=0.0,
        )
        return bars

    def _patch_sources(self, client: AkShareIndexClient, source_bars: dict[str, list]) -> None:
        """批量替换各源方法返回值，空列表代表"返回空数据"。"""
        mapping = {
            "_fetch_index_daily_tx": source_bars.get("tx", []),
            "_fetch_index_daily_csi": source_bars.get("csi", []),
            "_fetch_index_daily_em": source_bars.get("em", []),
            "_fetch_index_daily_zh_a_hist": source_bars.get("zh_a_hist", []),
            "_fetch_index_daily_sina": source_bars.get("sina", []),
        }
        patchers = [
            patch.object(client, name, return_value=value) for name, value in mapping.items()
        ]
        for p in patchers:
            p.start()
        return patchers

    def test_incomplete_source_falls_through(self, client: AkShareIndexClient) -> None:
        """中证源 OHLC 缺失超阈值时继续降级，由完整源提供数据。"""
        complete = self._complete_bars()
        incomplete = self._incomplete_bars()
        patchers = self._patch_sources(
            client, {"tx": [], "csi": incomplete, "em": complete, "zh_a_hist": [], "sina": []}
        )
        try:
            bars = client.fetch_index_daily("H30269")
        finally:
            for p in patchers:
                p.stop()
        assert bars == complete

    def test_all_incomplete_returns_best_effort(self, client: AkShareIndexClient) -> None:
        """所有源均不完整时回退首个有数据的源，保证有数据可用。"""
        incomplete = self._incomplete_bars()
        patchers = self._patch_sources(
            client, {"tx": [], "csi": incomplete, "em": [], "zh_a_hist": [], "sina": []}
        )
        try:
            bars = client.fetch_index_daily("H30269")
        finally:
            for p in patchers:
                p.stop()
        assert bars == incomplete

    def test_all_incomplete_prefers_more_valid_days(self, client: AkShareIndexClient) -> None:
        """都不完整时取 OHLC 完整日最多的源，历史更短但缺失更少的源不胜出。"""
        short = self._incomplete_bars()  # 3 根缺 1 根 → 完整 2 日
        start = date(2025, 1, 6)
        longer = [
            IndexDailyBar(
                trade_date=start + timedelta(days=i),
                open_price=float("nan") if i < 2 else 100.0,
                close_price=100.0,
                high_price=101.0,
                low_price=99.0,
                volume=1000.0,
                turnover=0.0,
            )
            for i in range(6)
        ]  # 6 根缺 2 根 → 完整 4 日
        patchers = self._patch_sources(
            client, {"tx": [], "csi": short, "em": longer, "zh_a_hist": [], "sina": []}
        )
        try:
            bars = client.fetch_index_daily("H11059")
        finally:
            for p in patchers:
                p.stop()
        assert bars == longer


class TestIndexValuation:
    """指数估值数据拉取。

    估值数据来源于中证指数官网（滚动市盈率），只有 PE，没有 PB。
    中证500 在上游偶有返回异常，单独处理。
    """

    @pytest.mark.parametrize("index_code", ["000300", "000016"])
    def test_fetch_valuation_stable(self, client: AkShareIndexClient, index_code: str) -> None:
        """验证沪深300/上证50能稳定拉取 PE 估值。"""
        try:
            valuations = _retry_fetch(lambda: client.fetch_index_valuation(index_code))
        except Exception:
            pytest.skip("上游中证官网暂时不可用")
        assert len(valuations) > 0, f"指数 {index_code} 应返回估值数据"
        latest = valuations[-1]
        assert isinstance(latest, IndexValuation)
        assert latest.trade_date is not None

    def test_fetch_valuation_000905(self, client: AkShareIndexClient) -> None:
        """中证500 估值（上游偶有异常，容错处理）。"""
        try:
            valuations = client.fetch_index_valuation("000905")
        except Exception:
            pytest.skip("上游中证官网中证500 估值暂时不可用")
        if len(valuations) == 0:
            pytest.skip("上游中证官网中证500 估值返回空")
        assert valuations[-1].trade_date is not None

    def test_unsupported_index_returns_empty(self, client: AkShareIndexClient) -> None:
        """无估值源的指数（深证系）应返回空列表。

        中证系指数已由中证官网兜底返回 PE（如 000688 → csindex），
        深证系（399xxx）无任何估值源，应返回空列表；请求失败会抛错，此时跳过。
        """
        try:
            valuations = client.fetch_index_valuation("399006")
        except Exception:
            pytest.skip("上游中证官网暂时不可用")
        assert valuations == []

    def test_percentile_calculated(self, client: AkShareIndexClient) -> None:
        """验证 PE 百分位被正确计算，中证官网来源不带 PB。"""
        try:
            valuations = _retry_fetch(lambda: client.fetch_index_valuation("000300"))
        except Exception:
            pytest.skip("上游中证官网暂时不可用")
        if len(valuations) < 10:
            pytest.skip("上游返回数据不足")
        # 检查中间某条数据的百分位是否被计算
        mid = valuations[len(valuations) // 2]
        assert mid.pe_percentile is not None, "PE 百分位应被计算"
        assert 0 <= mid.pe_percentile <= 100, "PE 百分位应在 0-100 之间"
        assert mid.pb is None and mid.pb_percentile is None, "中证官网不提供 PB"
        assert mid.source == "csindex"

    @pytest.mark.parametrize("index_code", ["000300", "000852", "000903", "000015", "399673"])
    def test_valuation_uses_csindex_only(self, index_code: str) -> None:
        """估值只走中证官网：原乐咕乐股覆盖的指数也不再调用乐咕接口（离线）。"""
        fake_client = AkShareIndexClient()
        expected = [
            IndexValuation(
                trade_date=date(2026, 11, 6),
                pe=12.0,
                pe_percentile=50.0,
                pb=None,
                pb_percentile=None,
                dividend_yield=None,
                source="csindex",
            )
        ]
        with (
            patch.object(fake_client, "_fetch_index_valuation_csi", return_value=expected) as csi,
            patch("akshare.stock_index_pe_lg") as pe_lg,
            patch("akshare.stock_index_pb_lg") as pb_lg,
        ):
            assert fake_client.fetch_index_valuation(index_code) == expected
        csi.assert_called_once_with(index_code)
        pe_lg.assert_not_called()
        pb_lg.assert_not_called()

    def test_csi_valuation_treats_empty_upstream_as_no_data(self) -> None:
        """官网未覆盖的指数（AkShare 对空表抛 Length mismatch）按无数据返回空列表（离线）。"""
        empty = ValueError("Length mismatch: Expected axis has 0 elements, new values have 16 elements")
        with patch("akshare.stock_zh_index_hist_csindex", side_effect=empty):
            assert AkShareIndexClient()._fetch_index_valuation_csi("399673") == []

    @pytest.mark.parametrize(
        "error",
        [ConnectionError("reset"), ValueError("Expecting value: line 1 column 1"), KeyError("data")],
    )
    def test_csi_valuation_raises_on_request_failure(self, error: Exception) -> None:
        """请求或解析失败必须抛出，修复缺口才不会把失败日期登记为上游缺失（离线）。"""
        with patch("akshare.stock_zh_index_hist_csindex", side_effect=error):
            with pytest.raises(type(error)):
                AkShareIndexClient()._fetch_index_valuation_csi("000300")


class TestHealthCheck:
    """连通性检测。"""

    def test_health_check_healthy(self, client: AkShareIndexClient) -> None:
        status = client.health_check()
        assert status.healthy is True
        assert status.latency_ms is not None and status.latency_ms > 0
