from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import akshare as ak

from quant_etf_api.domain.market_data.indicators import MACRO_INDICATORS
from quant_etf_api.infra.clients.base import BaseDataClient, HealthStatus


@dataclass
class MacroIndicator:
    """宏观指标数据结构。"""

    indicator_code: str
    indicator_name: str
    period: str
    value: float
    unit: str | None
    period_date: str | None = None  # 标准化日期：CPI/PMI 取当月首日，LPR 取报价日 ("YYYY-MM-DD")
    source: str = "akshare"  # 数据来源：akshare/tushare


def macro_record(code: str, period: str, value: float, source: str) -> MacroIndicator:
    """按指标注册表构造一条月度 / 季度宏观记录（period_date 取参考期首日）。

    Args:
        code: 指标代码（须在 ``MACRO_INDICATORS`` 中）。
        period: 参考期 'YYYY-MM'。
        value: 数值。
        source: 数据来源。

    Returns:
        MacroIndicator。
    """
    name, unit = MACRO_INDICATORS[code]
    return MacroIndicator(
        indicator_code=code,
        indicator_name=name,
        period=period,
        value=value,
        unit=unit,
        period_date=f"{period}-01",
        source=source,
    )


def _month_period(text: Any) -> str | None:
    """'2026年10月份' / '2026-10' 一类月份文本 → 'YYYY-MM'；无法识别时返回 None。"""
    match = re.search(r"(\d{4})\D+(\d{1,2})", str(text or ""))
    if match is None:
        return None
    return f"{match.group(1)}-{int(match.group(2)):02d}"


def _quarter_end_period(text: Any) -> str | None:
    """'2026年第1-3季度' → '2026-09'（累计季度取季末月）；无法识别时返回 None。"""
    match = re.search(r"(\d{4})年第(?:\d-)?(\d)季度", str(text or ""))
    if match is None:
        return None
    return f"{match.group(1)}-{int(match.group(2)) * 3:02d}"


def _is_missing(value: Any) -> bool:
    """空值或 NaN。"""
    return value is None or (isinstance(value, float) and value != value)


class AkShareMacroClient(BaseDataClient):
    """宏观指标客户端（基于 AkShare SDK）。

    封装 akshare 的 CPI（月度）、PMI（月度）、LPR 接口，
    统一返回 MacroIndicator 列表。
    """

    source_name = "akshare_macro"

    # ------------------------------------------------------------------
    # CPI 月度
    # ------------------------------------------------------------------

    def fetch_cpi_monthly(self) -> list[MacroIndicator]:
        """拉取中国月度 CPI 同比数据。

        Returns:
            MacroIndicator 列表，period 格式为 'YYYY-MM'
        """
        endpoint = "macro_china_cpi_monthly"
        self._log_request(endpoint)
        start = time.perf_counter()
        try:
            df = ak.macro_china_cpi_monthly()
        except Exception as e:
            self._log_error(endpoint, e, (time.perf_counter() - start) * 1000)
            raise

        results: list[MacroIndicator] = []
        for _, row in df.iterrows():
            d = row["日期"]
            val = row["今值"]
            if val is None or (isinstance(val, float) and val != val):
                continue
            period = d if isinstance(d, str) else d.strftime("%Y-%m")
            period_date = f"{period}-01"  # 统一为当月首日
            results.append(
                MacroIndicator(
                    indicator_code="cpi",
                    indicator_name="居民消费价格指数(CPI)同比",
                    period=period,
                    value=float(val),
                    unit="%",
                    period_date=period_date,
                )
            )
        elapsed = (time.perf_counter() - start) * 1000
        self._log_response(endpoint, len(results), elapsed)
        return results

    # ------------------------------------------------------------------
    # PMI 月度
    # ------------------------------------------------------------------

    def fetch_pmi(self) -> list[MacroIndicator]:
        """拉取中国制造业 PMI 月度数据。

        Returns:
            MacroIndicator 列表，period 格式为 'YYYY-MM'
        """
        endpoint = "macro_china_pmi"
        self._log_request(endpoint)
        start = time.perf_counter()
        try:
            df = ak.macro_china_pmi()
        except Exception as e:
            self._log_error(endpoint, e, (time.perf_counter() - start) * 1000)
            raise

        results: list[MacroIndicator] = []
        for _, row in df.iterrows():
            raw_period = str(row["月份"])
            # "2008年03月份" → "2008-03"
            m = re.match(r"(\d{4})年(\d{2})月份", raw_period)
            if not m:
                continue
            period = f"{m.group(1)}-{m.group(2)}"
            period_date = f"{period}-01"  # 统一为当月首日
            val = row["制造业-指数"]
            if val is None or (isinstance(val, float) and val != val):
                continue
            results.append(
                MacroIndicator(
                    indicator_code="pmi",
                    indicator_name="制造业采购经理指数(PMI)",
                    period=period,
                    value=float(val),
                    unit="%",
                    period_date=period_date,
                )
            )
        elapsed = (time.perf_counter() - start) * 1000
        self._log_response(endpoint, len(results), elapsed)
        return results

    # ------------------------------------------------------------------
    # LPR
    # ------------------------------------------------------------------

    def fetch_lpr(self) -> list[MacroIndicator]:
        """拉取中国 LPR（贷款市场报价利率）数据。

        Returns:
            MacroIndicator 列表，period 格式为 'YYYY-MM-DD'，
            每条包含 1 年期和 5 年期两个指标
        """
        endpoint = "macro_china_lpr"
        self._log_request(endpoint)
        start = time.perf_counter()
        try:
            df = ak.macro_china_lpr()
        except Exception as e:
            self._log_error(endpoint, e, (time.perf_counter() - start) * 1000)
            raise

        results: list[MacroIndicator] = []
        for _, row in df.iterrows():
            trade_date = str(row["TRADE_DATE"])
            lpr1y = row["LPR1Y"]
            lpr5y = row["LPR5Y"]
            if lpr1y is not None and not (isinstance(lpr1y, float) and lpr1y != lpr1y):
                results.append(
                    MacroIndicator(
                        indicator_code="lpr1y",
                        indicator_name="贷款市场报价利率(LPR) 1年期",
                        period=trade_date,
                        value=float(lpr1y),
                        unit="%",
                        period_date=trade_date,  # LPR 报价日即为 period_date
                    )
                )
            if lpr5y is not None and not (isinstance(lpr5y, float) and lpr5y != lpr5y):
                results.append(
                    MacroIndicator(
                        indicator_code="lpr5y",
                        indicator_name="贷款市场报价利率(LPR) 5年期",
                        period=trade_date,
                        value=float(lpr5y),
                        unit="%",
                        period_date=trade_date,
                    )
                )
        elapsed = (time.perf_counter() - start) * 1000
        self._log_response(endpoint, len(results), elapsed)
        return results

    # ------------------------------------------------------------------
    # 货币供应量（Tushare cn_m 的兜底）
    # ------------------------------------------------------------------

    def fetch_money_supply(self) -> list[MacroIndicator]:
        """拉取 M1 / M2 同比（macro_china_money_supply）。

        Returns:
            MacroIndicator 列表（m1_yoy、m2_yoy），period 为 'YYYY-MM'。
        """
        endpoint = "macro_china_money_supply"
        self._log_request(endpoint)
        start = time.perf_counter()
        try:
            df = ak.macro_china_money_supply()
        except Exception as e:
            self._log_error(endpoint, e, (time.perf_counter() - start) * 1000)
            raise
        results: list[MacroIndicator] = []
        for _, row in df.iterrows():
            match = re.search(r"(\d{4})\D+(\d{1,2})", str(row.get("月份") or ""))
            if match is None:
                continue
            period = f"{match.group(1)}-{int(match.group(2)):02d}"
            for code, column, name in (
                ("m1_yoy", "货币(M1)-同比增长", "狭义货币(M1)同比"),
                ("m2_yoy", "货币和准货币(M2)-同比增长", "广义货币(M2)同比"),
            ):
                value = row.get(column)
                if value is None or (isinstance(value, float) and value != value):
                    continue
                results.append(
                    MacroIndicator(
                        indicator_code=code,
                        indicator_name=name,
                        period=period,
                        value=float(value),
                        unit="%",
                        period_date=f"{period}-01",
                    )
                )
        self._log_response(endpoint, len(results), (time.perf_counter() - start) * 1000)
        return results

    # ------------------------------------------------------------------
    # 东方财富月度 / 季度表（PPI、新增贷款、工业增加值、社零、出口、GDP）
    # ------------------------------------------------------------------

    def _fetch_period_table(
        self,
        endpoint: str,
        code: str,
        column: str,
        period_of: Callable[[Any], str | None],
        period_column: str,
    ) -> list[MacroIndicator]:
        """拉取一张按参考期排列的东方财富宏观表，取单列数值。

        Args:
            endpoint: AkShare 函数名。
            code: 指标代码。
            column: 数值列名。
            period_of: 参考期文本 → 'YYYY-MM' 的解析函数。
            period_column: 参考期列名。

        Returns:
            MacroIndicator 列表（空值行跳过）。
        """
        self._log_request(endpoint)
        start = time.perf_counter()
        try:
            df = getattr(ak, endpoint)()
        except Exception as e:
            self._log_error(endpoint, e, (time.perf_counter() - start) * 1000)
            raise
        results: list[MacroIndicator] = []
        for _, row in df.iterrows():
            period = period_of(row.get(period_column))
            value = row.get(column)
            if period is None or _is_missing(value):
                continue
            results.append(macro_record(code, period, float(value), "akshare"))
        self._log_response(endpoint, len(results), (time.perf_counter() - start) * 1000)
        return results

    def fetch_ppi(self) -> list[MacroIndicator]:
        """PPI 同比（macro_china_ppi「当月同比增长」，Tushare cn_ppi 的兜底）。"""
        return self._fetch_period_table(
            "macro_china_ppi", "ppi_yoy", "当月同比增长", _month_period, "月份"
        )

    def fetch_new_loans(self) -> list[MacroIndicator]:
        """新增人民币贷款（macro_china_new_financial_credit「当月」，亿元）。"""
        return self._fetch_period_table(
            "macro_china_new_financial_credit", "new_loans", "当月", _month_period, "月份"
        )

    def fetch_industrial_production(self) -> list[MacroIndicator]:
        """规模以上工业增加值同比（macro_china_gyzjz；1 月与 2 月合并发布，1 月为空）。"""
        return self._fetch_period_table(
            "macro_china_gyzjz", "ip_yoy", "同比增长", _month_period, "月份"
        )

    def fetch_retail_sales(self) -> list[MacroIndicator]:
        """社会消费品零售总额同比（macro_china_consumer_goods_retail；2 月为 1-2 月合并值）。"""
        return self._fetch_period_table(
            "macro_china_consumer_goods_retail", "retail_yoy", "同比增长", _month_period, "月份"
        )

    def fetch_exports(self) -> list[MacroIndicator]:
        """出口金额同比（macro_china_hgjck「当月出口额-同比增长」，美元计）。"""
        return self._fetch_period_table(
            "macro_china_hgjck", "exports_yoy", "当月出口额-同比增长", _month_period, "月份"
        )

    def fetch_gdp(self) -> list[MacroIndicator]:
        """GDP 累计同比（macro_china_gdp，参考期记季末月；Tushare cn_gdp 的兜底）。"""
        return self._fetch_period_table(
            "macro_china_gdp", "gdp_yoy", "国内生产总值-同比增长", _quarter_end_period, "季度"
        )

    def fetch_social_financing(self) -> list[MacroIndicator]:
        """社融存量没有稳定的 AkShare 对应接口：兜底返回空（只用 Tushare）。

        Returns:
            空列表。
        """
        return []

    # ------------------------------------------------------------------
    # 便捷方法：拉取所有宏观指标
    # ------------------------------------------------------------------

    def fetch_all(self) -> list[MacroIndicator]:
        """拉取所有宏观指标（CPI + PMI + LPR）。

        Returns:
            合并后的 MacroIndicator 列表
        """
        all_indicators: list[MacroIndicator] = []
        for name, fetcher in [
            ("CPI", self.fetch_cpi_monthly),
            ("PMI", self.fetch_pmi),
            ("LPR", self.fetch_lpr),
        ]:
            try:
                all_indicators.extend(fetcher())
            except Exception as e:
                self._logger.warning("拉取 %s 失败: %s", name, e)
        return all_indicators

    # ------------------------------------------------------------------
    # 健康检测
    # ------------------------------------------------------------------

    def health_check(self) -> HealthStatus:
        """通过拉取 PMI 数据检测连通性。"""
        try:
            start = time.perf_counter()
            indicators = self.fetch_pmi()
            elapsed = (time.perf_counter() - start) * 1000
            ok = len(indicators) > 0
            return HealthStatus(
                healthy=ok,
                message="AkShare 宏观接口可达" if ok else "AkShare 宏观接口返回空数据",
                latency_ms=elapsed,
            )
        except Exception as e:
            return HealthStatus(healthy=False, message=str(e))
