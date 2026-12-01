"""海外数据客户端：FRED（美国月度宏观、联邦基金目标利率）、CBOE（VIX）与新浪美股指数。

客户端只负责拉取与归一化：

- 日频观测返回 :class:`MarketIndicatorPoint`，日期为美国日期，由服务层对齐到 A 股可见交易日；
- 美国月度宏观返回参考月记录（period 'YYYY-MM'），发布滞后由
  ``factors/macro_period`` 登记，值为 FRED 当前（含修订）的数值。

CPI 取未季调指数（不做季节性修订）按 12 个月前同月计算同比；非农取季调就业总人数的月度
变动并换算为万人。
"""

from __future__ import annotations

import csv
import io
import time
from datetime import date, datetime
from typing import Any

import requests

from quant_etf_api.domain.market_data.indicators import MarketIndicatorPoint
from quant_etf_api.infra.clients.akshare_macro import MacroIndicator, macro_record
from quant_etf_api.infra.clients.base import BaseDataClient
from quant_etf_api.infra.clients.retry_decorator import with_retry

_FRED_CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"
_CBOE_VIX_URL = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"
_HTTP_TIMEOUT = 30
# 美国月度宏观的拉取起点（同比需要再往前 12 个月）
_US_MACRO_START = date(2004, 1, 1)
# 新浪美股指数代码 → 指标代码
_SINA_US_INDEXES: dict[str, str] = {".INX": "spx", ".IXIC": "ixic", ".HXC": "hxc"}


def _parse_float(text: Any) -> float | None:
    """FRED / CBOE 数值文本 → float；空值与 FRED 缺失标记 '.' 返回 None。"""
    raw = str(text or "").strip()
    if raw in ("", "."):
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def _get_text(url: str, params: dict[str, str] | None = None) -> str:
    """GET 文本内容，非 2xx 状态抛错。"""
    response = requests.get(url, params=params, timeout=_HTTP_TIMEOUT)
    response.raise_for_status()
    return response.text


class FredClient(BaseDataClient):
    """FRED 公开 CSV 下载（无需 API Key）。"""

    source_name = "fred"

    @with_retry()
    def fetch_series(self, series_id: str, start: date) -> list[tuple[date, float]]:
        """拉取一条 FRED 序列。

        Args:
            series_id: FRED 序列代码，如 CPIAUCNS。
            start: 起始观测日（含）。

        Returns:
            (观测日, 数值) 升序列表；缺失值跳过。
        """
        params = {"id": series_id, "cosd": start.isoformat()}
        self._log_request("fredgraph.csv", params)
        begin = time.perf_counter()
        try:
            text = _get_text(_FRED_CSV_URL, params)
        except Exception as exc:
            self._log_error("fredgraph.csv", exc, (time.perf_counter() - begin) * 1000)
            raise
        rows: list[tuple[date, float]] = []
        reader = csv.reader(io.StringIO(text))
        next(reader, None)
        for record in reader:
            if len(record) < 2:
                continue
            try:
                day = date.fromisoformat(record[0].strip())
            except ValueError:
                continue
            value = _parse_float(record[1])
            if value is not None and day >= start:
                rows.append((day, value))
        rows.sort()
        self._log_response("fredgraph.csv", len(rows), (time.perf_counter() - begin) * 1000)
        return rows


class UsMacroClient:
    """美国月度宏观（FRED）：CPI 同比、核心 CPI 同比、非农就业月变动、失业率。"""

    def __init__(self, fred: FredClient | None = None) -> None:
        """初始化。

        Args:
            fred: FRED 客户端（测试可注入）。
        """
        self._fred = fred or FredClient()

    def fetch_us_macro(self) -> list[MacroIndicator]:
        """拉取全部美国月度宏观指标。

        Returns:
            MacroIndicator 列表，period 为参考月 'YYYY-MM'，source="fred"。
        """
        results: list[MacroIndicator] = []
        for code, series_id in (("us_cpi_yoy", "CPIAUCNS"), ("us_core_cpi_yoy", "CPILFENS")):
            results.extend(self._yoy(code, self._fred.fetch_series(series_id, _US_MACRO_START)))
        payrolls = self._fred.fetch_series("PAYEMS", _US_MACRO_START)
        for (prev_day, prev), (day, value) in zip(payrolls, payrolls[1:], strict=False):
            if _months_between(prev_day, day) == 1:
                # PAYEMS 单位为千人，月变动换算为万人
                results.append(macro_record("us_nfp", _period(day), (value - prev) / 10, "fred"))
        for day, value in self._fred.fetch_series("UNRATE", _US_MACRO_START):
            results.append(macro_record("us_unemployment", _period(day), value, "fred"))
        return results

    @staticmethod
    def _yoy(code: str, series: list[tuple[date, float]]) -> list[MacroIndicator]:
        """按 12 个月前同月的指数计算同比（%）；缺同月基数的月份不出值。"""
        by_month = {(day.year, day.month): value for day, value in series}
        results: list[MacroIndicator] = []
        for day, value in series:
            base = by_month.get((day.year - 1, day.month))
            if base:
                results.append(macro_record(code, _period(day), (value / base - 1) * 100, "fred"))
        return results


def _period(day: date) -> str:
    """观测日 → 参考月 'YYYY-MM'。"""
    return day.strftime("%Y-%m")


def _months_between(earlier: date, later: date) -> int:
    """两个日期之间相差的自然月数。"""
    return (later.year - earlier.year) * 12 + later.month - earlier.month


class OverseasMarketClient(BaseDataClient):
    """海外日频行情：联邦基金目标利率上限（FRED）、VIX（CBOE）、美股指数（新浪）。"""

    source_name = "overseas_market"

    def __init__(self, fred: FredClient | None = None) -> None:
        """初始化。

        Args:
            fred: FRED 客户端（测试可注入）。
        """
        super().__init__()
        self._fred = fred or FredClient()

    def fetch_fed_upper(self, start: date) -> list[MarketIndicatorPoint]:
        """联邦基金目标利率区间上限（FRED DFEDTARU，日频含周末，%）。

        Args:
            start: 起始日（含）。

        Returns:
            ``us_fed_upper`` 观测点。
        """
        return [
            MarketIndicatorPoint("us_fed_upper", day, value, "fred")
            for day, value in self._fred.fetch_series("DFEDTARU", start)
        ]

    @with_retry()
    def fetch_vix(self, start: date) -> list[MarketIndicatorPoint]:
        """VIX 收盘（CBOE 官方历史文件，日期 MM/DD/YYYY）。

        Args:
            start: 起始日（含）。

        Returns:
            ``vix`` 观测点。
        """
        self._log_request("VIX_History.csv", {})
        begin = time.perf_counter()
        try:
            text = _get_text(_CBOE_VIX_URL)
        except Exception as exc:
            self._log_error("VIX_History.csv", exc, (time.perf_counter() - begin) * 1000)
            raise
        points: list[MarketIndicatorPoint] = []
        for record in csv.DictReader(io.StringIO(text)):
            try:
                day = datetime.strptime(str(record.get("DATE") or "").strip(), "%m/%d/%Y").date()
            except ValueError:
                continue
            value = _parse_float(record.get("CLOSE"))
            if value is not None and value > 0 and day >= start:
                points.append(MarketIndicatorPoint("vix", day, value, "cboe"))
        self._log_response("VIX_History.csv", len(points), (time.perf_counter() - begin) * 1000)
        return points

    @with_retry()
    def fetch_us_indexes(self, start: date) -> list[MarketIndicatorPoint]:
        """标普 500、纳斯达克综合、纳斯达克中国金龙收盘（AkShare index_us_stock_sina）。

        Args:
            start: 起始日（含）。

        Returns:
            ``spx`` / ``ixic`` / ``hxc`` 观测点。
        """
        import akshare as ak

        points: list[MarketIndicatorPoint] = []
        for symbol, code in _SINA_US_INDEXES.items():
            self._log_request("index_us_stock_sina", {"symbol": symbol})
            df: Any = ak.index_us_stock_sina(symbol=symbol)
            if df is None or df.empty:
                continue
            for _, row in df.iterrows():
                raw_day = row.get("date")
                day = raw_day if isinstance(raw_day, date) else _parse_iso(raw_day)
                value = _parse_float(row.get("close"))
                if day is not None and value is not None and value > 0 and day >= start:
                    points.append(MarketIndicatorPoint(code, day, value, "akshare"))
        return points


def _parse_iso(value: Any) -> date | None:
    """'YYYY-MM-DD' 文本 → date；无法识别时返回 None。"""
    try:
        return date.fromisoformat(str(value).strip()[:10])
    except ValueError:
        return None
