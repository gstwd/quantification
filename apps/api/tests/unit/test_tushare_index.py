"""测试 TushareIndexClient（Tushare Pro 指数日线）。"""

from __future__ import annotations

import sys
from unittest.mock import patch

import pandas as pd
import pytest

from quant_etf_api.config.settings import Settings
from quant_etf_api.infra.clients import tushare_index
from quant_etf_api.infra.clients.index_daily_common import is_ohlc_complete
from quant_etf_api.infra.clients.tushare_index import TushareIndexClient


@pytest.fixture(autouse=True)
def _clear_suffix_cache() -> None:
    """每个用例前清空进程级后缀缓存，避免用例之间互相影响。"""
    tushare_index._RESOLVED_SUFFIX.clear()


def _index_daily_df() -> pd.DataFrame:
    """构造 tushare pro.index_daily 返回（amount 单位千元）。"""
    return pd.DataFrame(
        {
            "ts_code": ["000300.SH"] * 3,
            "trade_date": ["20260105", "20260106", "20260107"],
            "close": [4717.75, 4790.69, 4776.67],
            "open": [4661.62, 4719.21, 4796.93],
            "high": [4721.64, 4790.69, 4802.60],
            "low": [4661.62, 4718.01, 4751.07],
            "pre_close": [4629.65, 4717.75, 4790.69],
            "change": [88.10, 72.94, -14.02],
            "pct_chg": [1.90, 1.55, -0.29],
            "vol": [234144839.0, 296970686.0, 259095564.0],  # 手
            "amount": [630577351.311, 725414566.873, 664897929.361],  # 千元
        }
    )


def _fake_tushare(df: pd.DataFrame, data_ts_codes: set[str] | None = None):
    """构造 tushare 假模块（仅暴露 set_token / pro_api）。

    Args:
        df: index_daily 返回的预置数据。
        data_ts_codes: 只有这些 ts_code 返回数据、其余返回空表；None 表示全部返回数据。
    """
    captured: dict = {}

    class _FakePro:
        def __init__(self) -> None:
            self.calls: list[dict] = []

        def index_daily(self, **kwargs) -> pd.DataFrame:
            """记录参数并返回预置数据。"""
            self.calls.append(kwargs)
            if data_ts_codes is not None and kwargs["ts_code"] not in data_ts_codes:
                return df.iloc[0:0]
            return df

    class _FakeTushare:
        def __init__(self) -> None:
            self.pro = _FakePro()

        def set_token(self, token: str) -> None:
            captured["token"] = token

        def pro_api(self):
            return self.pro

    return _FakeTushare(), captured


class TestTushareIndexClient:
    """Tushare Pro 指数日线客户端。"""

    def test_not_configured_returns_empty(self) -> None:
        """未配置 Token 时跳过该数据源（返回空列表）。"""
        client = TushareIndexClient(token="")
        assert client.is_configured() is False
        assert client.fetch_index_daily("000300") == []

    def test_ts_code_mapping_and_amount_unit(self) -> None:
        """ts_code 后缀映射正确，成交额千元 ×1000 转元。"""
        fake, _ = _fake_tushare(_index_daily_df())
        with patch.dict(sys.modules, {"tushare": fake}):
            client = TushareIndexClient(token="test-token")
            bars = client.fetch_index_daily("000300", "20260101", "20260131")

        assert fake.pro.calls[0]["ts_code"] == "000300.SH"
        assert fake.pro.calls[0]["start_date"] == "20260101"
        assert fake.pro.calls[0]["end_date"] == "20260131"
        assert len(bars) == 3
        assert bars[0].volume == 234144839.0  # 手
        assert bars[0].turnover == 630577351311.0  # 千元 → 元
        assert is_ohlc_complete(bars) is True

    def test_sz_suffix(self) -> None:
        """深证指数使用 .SZ 后缀。"""
        fake, _ = _fake_tushare(_index_daily_df())
        with patch.dict(sys.modules, {"tushare": fake}):
            client = TushareIndexClient(token="test-token")
            client.fetch_index_daily("399001")
        assert fake.pro.calls[0]["ts_code"] == "399001.SZ"

    def test_csi_suffix_for_h_series(self) -> None:
        """H 开头中证策略指数使用 .CSI 后缀（如 H30269 红利低波）。"""
        fake, _ = _fake_tushare(_index_daily_df())
        with patch.dict(sys.modules, {"tushare": fake}):
            client = TushareIndexClient(token="test-token")
            client.fetch_index_daily("H30269")
        assert fake.pro.calls[0]["ts_code"] == "H30269.CSI"

    def test_csi_fallback_for_000_code_and_cached(self) -> None:
        """000 开头的中证指数按 .SH 为空时回退 .CSI，确认后后续请求直接用 .CSI。"""
        fake, _ = _fake_tushare(_index_daily_df(), data_ts_codes={"000813.CSI"})
        with patch.dict(sys.modules, {"tushare": fake}):
            client = TushareIndexClient(token="test-token")
            bars = client.fetch_index_daily("000813")
            client.fetch_index_daily("000813", "20260101", "20260131")
        assert [c["ts_code"] for c in fake.pro.calls] == [
            "000813.SH",
            "000813.CSI",
            "000813.CSI",
        ]
        assert len(bars) == 3

    def test_resolved_suffix_skips_probe_on_empty_window(self) -> None:
        """已确认 .SH 的指数在空窗口（节假日/未更新）时不再多打 .CSI 探测。"""
        fake, _ = _fake_tushare(_index_daily_df(), data_ts_codes={"000300.SH"})
        with patch.dict(sys.modules, {"tushare": fake}):
            client = TushareIndexClient(token="test-token")
            client.fetch_index_daily("000300")
            fake_empty, _ = _fake_tushare(_index_daily_df(), data_ts_codes=set())
            client._pro = fake_empty.pro
            assert client.fetch_index_daily("000300", "20260101", "20260102") == []
        assert [c["ts_code"] for c in fake_empty.pro.calls] == ["000300.SH"]

    def test_all_suffixes_empty_returns_empty(self) -> None:
        """全部候选后缀都无数据时返回空列表，且不记入缓存。"""
        fake, _ = _fake_tushare(_index_daily_df(), data_ts_codes=set())
        with patch.dict(sys.modules, {"tushare": fake}):
            client = TushareIndexClient(token="test-token")
            assert client.fetch_index_daily("000999") == []
        assert [c["ts_code"] for c in fake.pro.calls] == ["000999.SH", "000999.CSI"]
        assert "000999" not in tushare_index._RESOLVED_SUFFIX

    def test_descending_input_sorted_ascending(self) -> None:
        """Tushare 倒序返回时统一升序，保证 prev_close/change_pct 方向正确。"""
        df = _index_daily_df().iloc[::-1].reset_index(drop=True)
        fake, _ = _fake_tushare(df)
        with patch.dict(sys.modules, {"tushare": fake}):
            client = TushareIndexClient(token="test-token")
            bars = client.fetch_index_daily("000300", "20260101", "20260131")
        assert [b.trade_date.isoformat() for b in bars] == [
            "2026-01-05",
            "2026-01-06",
            "2026-01-07",
        ]
        assert bars[1].prev_close_price == bars[0].close_price
        assert bars[1].change_pct == round(
            (bars[1].close_price - bars[0].close_price) / bars[0].close_price * 100,
            4,
        )


def test_default_index_daily_source_order_excludes_akshare() -> None:
    """指数日线缺省数据源不含 akshare，tushare 为首选。"""
    default = Settings.model_fields["index_daily_source_order"].default
    assert default.split(",") == ["tushare", "tickflow", "baostock"]
