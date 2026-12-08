"""基金持有人结构客户端：东方财富基金档案（F10）“持有人结构”页。

页面按报告期（半年报 / 年报的 6 月 30 日、12 月 31 日）列出机构、个人、内部持有比例与
总份额（亿份）。客户端只负责拉取与归一化，期末收盘价由服务层另行补齐。该接口是网页数据
接口而非官方 API，上游改版或失败时由服务层记错误，不覆盖已有数据。
"""

from __future__ import annotations

import re
import time
from datetime import datetime

import requests

from quant_etf_api.domain.market_data.etf_flow import EtfHolderStructure
from quant_etf_api.infra.clients.base import BaseDataClient
from quant_etf_api.infra.clients.retry_decorator import with_retry

_HOLDER_URL = "https://fundf10.eastmoney.com/FundArchivesDatas.aspx"
_HTTP_TIMEOUT = 20
_HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://fundf10.eastmoney.com/"}
_ROW_RE = re.compile(r"<tr>(.*?)</tr>", re.S)
_CELL_RE = re.compile(r"<td[^>]*>(.*?)</td>", re.S)


def parse_holder_structure(ts_code: str, html: str) -> list[EtfHolderStructure]:
    """解析持有人结构表格。

    Args:
        ts_code: ETF 的 Tushare 代码（写入结果）。
        html: 接口返回的原文（内含表格 HTML）。

    Returns:
        按报告期升序的持有人结构；总份额为“---”、比例无法解析的行跳过。
    """
    rows: list[EtfHolderStructure] = []
    for row_html in _ROW_RE.findall(html):
        cells = [re.sub(r"<[^>]+>", "", cell).strip() for cell in _CELL_RE.findall(row_html)]
        if len(cells) < 5:
            continue
        try:
            period_end = datetime.strptime(cells[0], "%Y-%m-%d").date()
            inst_ratio = float(cells[1].rstrip("%")) / 100
            total_share = float(cells[4])
        except ValueError:
            continue
        if total_share <= 0 or not 0 <= inst_ratio <= 1:
            continue
        rows.append(
            EtfHolderStructure(
                ts_code=ts_code,
                period_end=period_end,
                inst_ratio=inst_ratio,
                total_share=total_share,
                period_close=None,
                source="eastmoney",
            )
        )
    return sorted(rows, key=lambda item: item.period_end)


class EastmoneyFundHolderClient(BaseDataClient):
    """东方财富基金 F10 持有人结构。"""

    source_name = "eastmoney_fund_f10"

    @with_retry()
    def fetch_holder_structure(self, ts_code: str) -> list[EtfHolderStructure]:
        """拉取一只 ETF 全部报告期的持有人结构。

        Args:
            ts_code: Tushare 代码，如 510300.SH（请求时取前 6 位）。

        Returns:
            按报告期升序的持有人结构，``period_close`` 为 None。

        Raises:
            requests.HTTPError: 非 2xx 响应。
        """
        params = {"type": "cyrjg", "code": ts_code.split(".")[0]}
        self._log_request("cyrjg", params)
        begin = time.perf_counter()
        try:
            response = requests.get(
                _HOLDER_URL, params=params, headers=_HEADERS, timeout=_HTTP_TIMEOUT
            )
            response.raise_for_status()
        except Exception as exc:
            self._log_error("cyrjg", exc, (time.perf_counter() - begin) * 1000)
            raise
        rows = parse_holder_structure(ts_code, response.text)
        self._log_response("cyrjg", len(rows), (time.perf_counter() - begin) * 1000)
        return rows
