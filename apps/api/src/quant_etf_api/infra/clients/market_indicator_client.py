"""日频市场指标客户端：Tushare（两融 / 股指期货 / 股指期权 / SHIBOR / 美债 / 外汇 /
宽基 ETF 份额与收盘）与 AkShare（中国国债收益率、存款类机构质押式回购利率）。

客户端只负责拉取与归一化，返回 :class:`MarketIndicatorPoint`；增量区间、写库、海外日期
对齐与失败处理由服务层编排。Tushare 中债收益率曲线（yc_cb）需要单独权限，中国国债
收益率改用 AkShare ``bond_zh_us_rate``（中国国债收益率 2 年 / 10 年，%）。

美债与外汇返回的是美国 / 纽约日期：FXCM 日线以“纽约 17:00 开盘的交易时段”的开始日标记，
收盘落在下一个纽约日，本模块把它归一化为收盘所在的纽约日期，再由服务层对齐到 A 股可见日。
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import date, timedelta
from typing import Any

from quant_etf_api.domain.market_data.indicators import (
    FUTURES_PRODUCTS,
    OPTION_PRODUCTS,
    MarketIndicatorPoint,
)
from quant_etf_api.infra.clients.base import BaseDataClient
from quant_etf_api.infra.clients.retry_decorator import with_retry
from quant_etf_api.infra.clients.tushare_market import (
    _parse_yyyymmdd as _to_date,
)
from quant_etf_api.infra.clients.tushare_market import (
    _to_float,
    _TushareBaseMixin,
)

# 两融金额由元换算为亿元
_YUAN_PER_YI = 1e8
# 两融汇总只取沪深两市（北交所 2021 年起才有，纳入会让序列出现结构性跳变）
_MARGIN_EXCHANGES = ("SSE", "SZSE")
# 单次 Tushare 调用的尝试次数（期权逐日拉取与分组回补共用）
_OPTION_DAY_ATTEMPTS = 3
# SHIBOR 期限列 → 指标代码
_SHIBOR_TENORS = {"on": "shibor_on", "1w": "shibor_1w", "3m": "shibor_3m"}
# 存款类机构质押式回购定盘利率列 → 指标代码
_REPO_COLUMNS = {"FDR001": "dr001", "FDR007": "dr007"}
# ICE 美元指数公式：50.14348112 × Π 货币对^权重（EUR、GBP 以 XXXUSD 报价，权重取负）
_DXY_CONSTANT = 50.14348112
_DXY_WEIGHTS: dict[str, float] = {
    "EURUSD": -0.576,
    "USDJPY": 0.136,
    "GBPUSD": -0.119,
    "USDCAD": 0.091,
    "USDSEK": 0.042,
    "USDCHF": 0.036,
}


def _year_chunks(start: date, end: date) -> list[tuple[date, date]]:
    """把区间切成按自然年的子区间（控制单次调用的返回行数）。"""
    chunks: list[tuple[date, date]] = []
    cursor = start
    while cursor <= end:
        chunk_end = min(end, date(cursor.year, 12, 31))
        chunks.append((cursor, chunk_end))
        cursor = chunk_end + timedelta(days=1)
    return chunks


def _ymd(day: date) -> str:
    """日期 → Tushare 的 YYYYMMDD。"""
    return day.strftime("%Y%m%d")


class TushareMarketIndicatorClient(_TushareBaseMixin, BaseDataClient):
    """Tushare 日频市场指标客户端（margin / fut_* / opt_* / fund_share / fund_daily / fund_basic）。"""

    source_name = "tushare_market_indicator"

    def fetch_margin(self, start: date, end: date) -> list[MarketIndicatorPoint]:
        """沪深两市融资余额、融资买入额、融券余额（亿元）。

        Args:
            start: 起始交易日（含）。
            end: 截止交易日（含）。

        Returns:
            按交易日汇总后的观测点；某交易日缺任一交易所时跳过该日（避免半边加总）。
        """
        totals: dict[date, dict[str, dict[str, float]]] = {}
        for chunk_start, chunk_end in _year_chunks(start, end):
            df = self._fetch_retry("margin", start_date=_ymd(chunk_start), end_date=_ymd(chunk_end))
            if df is None or df.empty:
                continue
            for _, row in df.iterrows():
                exchange = str(row.get("exchange_id") or "")
                day = _to_date(row.get("trade_date"))
                if exchange not in _MARGIN_EXCHANGES or day is None:
                    continue
                totals.setdefault(day, {})[exchange] = {
                    "rzye": _to_float(row.get("rzye")),
                    "rzmre": _to_float(row.get("rzmre")),
                    "rqye": _to_float(row.get("rqye")),
                }
        points: list[MarketIndicatorPoint] = []
        for day, by_exchange in sorted(totals.items()):
            if set(by_exchange) != set(_MARGIN_EXCHANGES):
                continue
            for field in ("rzye", "rzmre", "rqye"):
                values = [item[field] for item in by_exchange.values()]
                if any(v is None for v in values):
                    continue
                total = sum(v for v in values if v is not None) / _YUAN_PER_YI
                points.append(MarketIndicatorPoint(f"margin_{field}", day, total, "tushare"))
        return points

    def fetch_futures(self, product: str, start: date, end: date) -> list[MarketIndicatorPoint]:
        """股指期货主力连续收盘与当日主力合约剩余自然日。

        Args:
            product: 品种（if / ih / ic / im）。
            start: 起始交易日（含）。
            end: 截止交易日（含）。

        Returns:
            ``fut_<品种>_close`` 与 ``fut_<品种>_dte`` 观测点。
        """
        continuous, _spot = FUTURES_PRODUCTS[product]
        delist = self._contract_delist_dates()
        points: list[MarketIndicatorPoint] = []
        for chunk_start, chunk_end in _year_chunks(start, end):
            daily = self._fetch_retry(
                "fut_daily",
                ts_code=continuous,
                start_date=_ymd(chunk_start),
                end_date=_ymd(chunk_end),
            )
            if daily is not None and not daily.empty:
                for _, row in daily.iterrows():
                    day = _to_date(row.get("trade_date"))
                    close = _to_float(row.get("close"))
                    if day is not None and close is not None and close > 0:
                        points.append(
                            MarketIndicatorPoint(f"fut_{product}_close", day, close, "tushare")
                        )
            mapping = self._fetch_retry(
                "fut_mapping",
                ts_code=continuous,
                start_date=_ymd(chunk_start),
                end_date=_ymd(chunk_end),
            )
            if mapping is not None and not mapping.empty:
                for _, row in mapping.iterrows():
                    day = _to_date(row.get("trade_date"))
                    expiry = delist.get(str(row.get("mapping_ts_code") or ""))
                    if day is not None and expiry is not None and expiry >= day:
                        points.append(
                            MarketIndicatorPoint(
                                f"fut_{product}_dte", day, float((expiry - day).days), "tushare"
                            )
                        )
        return points

    def fetch_option_pcr(self, trade_dates: Iterable[date]) -> list[MarketIndicatorPoint]:
        """中金所股指期权逐日 PCR（认沽 / 认购，成交量与持仓量两种口径）。

        每个交易日一次 opt_daily 调用覆盖全部品种；认购或认沽合计为 0 的品种当日不出值。

        Args:
            trade_dates: 需要拉取的交易日。

        Returns:
            ``opt_<品种>_pcr_vol`` / ``opt_<品种>_pcr_oi`` 观测点。
        """
        contracts = self._option_contracts()
        products = {code: product for product, code in OPTION_PRODUCTS.items()}
        points: list[MarketIndicatorPoint] = []
        self.failed_option_days: list[date] = []
        for day in sorted(set(trade_dates)):
            df = self._fetch_day_with_retry(day)
            if df is None or df.empty:
                continue
            sums: dict[str, dict[str, float]] = {}
            for _, row in df.iterrows():
                info = contracts.get(str(row.get("ts_code") or ""))
                if info is None or info[1] not in products:
                    continue
                call_put, underlying = info
                bucket = sums.setdefault(products[underlying], {})
                for field in ("vol", "oi"):
                    value = _to_float(row.get(field)) or 0.0
                    key = f"{call_put}_{field}"
                    bucket[key] = bucket.get(key, 0.0) + value
            for product, bucket in sums.items():
                for field in ("vol", "oi"):
                    calls = bucket.get(f"C_{field}", 0.0)
                    puts = bucket.get(f"P_{field}", 0.0)
                    if calls > 0:
                        points.append(
                            MarketIndicatorPoint(
                                f"opt_{product}_pcr_{field}", day, puts / calls, "tushare"
                            )
                        )
        return points

    def fetch_shibor(self, start: date, end: date) -> list[MarketIndicatorPoint]:
        """SHIBOR 隔夜 / 1 周 / 3 个月（%）。

        Args:
            start: 起始日（含）。
            end: 截止日（含）。

        Returns:
            ``shibor_on`` / ``shibor_1w`` / ``shibor_3m`` 观测点。
        """
        points: list[MarketIndicatorPoint] = []
        for chunk_start, chunk_end in _year_chunks(start, end):
            df = self._fetch_retry("shibor", start_date=_ymd(chunk_start), end_date=_ymd(chunk_end))
            if df is None or df.empty:
                continue
            for _, row in df.iterrows():
                day = _to_date(row.get("date"))
                if day is None:
                    continue
                for column, code in _SHIBOR_TENORS.items():
                    value = _to_float(row.get(column))
                    if value is not None:
                        points.append(MarketIndicatorPoint(code, day, value, "tushare"))
        return points

    def fetch_us_yields(self, start: date, end: date) -> list[MarketIndicatorPoint]:
        """美国国债名义收益率 2 年 / 10 年（us_tycr）与 10 年实际收益率（us_trycr），%。

        Args:
            start: 起始日（美国日期，含）。
            end: 截止日（美国日期，含）。

        Returns:
            ``us2y`` / ``us10y`` / ``us_real10y`` 观测点，日期为美国日期。
        """
        points: list[MarketIndicatorPoint] = []
        specs = (
            ("us_tycr", (("y2", "us2y"), ("y10", "us10y"))),
            ("us_trycr", (("y10", "us_real10y"),)),
        )
        for chunk_start, chunk_end in _year_chunks(start, end):
            for endpoint, columns in specs:
                df = self._fetch_retry(
                    endpoint, start_date=_ymd(chunk_start), end_date=_ymd(chunk_end)
                )
                if df is None or df.empty:
                    continue
                for _, row in df.iterrows():
                    day = _to_date(row.get("date"))
                    if day is None:
                        continue
                    for column, code in columns:
                        value = _to_float(row.get(column))
                        if value is not None:
                            points.append(MarketIndicatorPoint(code, day, value, "tushare"))
        return points

    def fetch_fx(self, start: date, end: date) -> list[MarketIndicatorPoint]:
        """美元兑离岸人民币与 ICE 公式合成的美元指数（FXCM 日线买卖中间价）。

        FXCM 交易时段为纽约周日 17:00 至周五 16:55，日线以时段开始日标记；这里把标记日
        加一天归一化为收盘所在的纽约日期，并丢弃周五 / 周六标记的休市残余行。美元指数
        只在六个货币对同日都有报价时合成。

        Args:
            start: 起始日（纽约日期，含）。
            end: 截止日（纽约日期，含）。

        Returns:
            ``usdcnh`` / ``dxy`` 观测点，日期为纽约收盘日期。
        """
        pairs = ("USDCNH", *_DXY_WEIGHTS)
        closes: dict[str, dict[date, float]] = {pair: {} for pair in pairs}
        for chunk_start, chunk_end in _year_chunks(start - timedelta(days=1), end):
            for pair in pairs:
                df = self._fetch_retry(
                    "fx_daily",
                    ts_code=f"{pair}.FXCM",
                    start_date=_ymd(chunk_start),
                    end_date=_ymd(chunk_end),
                )
                if df is None or df.empty:
                    continue
                for _, row in df.iterrows():
                    label = _to_date(row.get("trade_date"))
                    bid = _to_float(row.get("bid_close"))
                    ask = _to_float(row.get("ask_close"))
                    if label is None or bid is None or ask is None or label.weekday() in (4, 5):
                        continue
                    close_day = label + timedelta(days=1)
                    if start <= close_day <= end and bid > 0 and ask > 0:
                        closes[pair][close_day] = (bid + ask) / 2
        points = [
            MarketIndicatorPoint("usdcnh", day, value, "tushare")
            for day, value in sorted(closes["USDCNH"].items())
        ]
        common = set.intersection(*(set(closes[pair]) for pair in _DXY_WEIGHTS))
        for day in sorted(common):
            value = _DXY_CONSTANT
            for pair, weight in _DXY_WEIGHTS.items():
                value *= closes[pair][day] ** weight
            points.append(MarketIndicatorPoint("dxy", day, value, "tushare"))
        return points

    def fetch_etf_shares(self, ts_code: str, start: date, end: date) -> dict[date, float]:
        """宽基 ETF 逐日份额（万份，Tushare fund_share）。

        Args:
            ts_code: ETF 的 Tushare 代码，如 510300.SH。
            start: 起始日（含）。
            end: 截止日（含）。

        Returns:
            {交易日: 份额}；份额缺失或非正的行跳过。
        """
        shares: dict[date, float] = {}
        # 单次调用返回行数有上限，按自然年切片
        for chunk_start, chunk_end in _year_chunks(start, end):
            df = self._fetch_retry(
                "fund_share",
                ts_code=ts_code,
                start_date=_ymd(chunk_start),
                end_date=_ymd(chunk_end),
            )
            if df is None or df.empty:
                continue
            for _, row in df.iterrows():
                day = _to_date(row.get("trade_date"))
                value = _to_float(row.get("fd_share"))
                if day is not None and value is not None and value > 0:
                    shares[day] = value
        return shares

    def fetch_etf_closes(self, ts_code: str, start: date, end: date) -> dict[date, float]:
        """宽基 ETF 逐日收盘价（元，Tushare fund_daily，未复权）。

        Args:
            ts_code: ETF 的 Tushare 代码。
            start: 起始日（含）。
            end: 截止日（含）。

        Returns:
            {交易日: 收盘价}；收盘缺失或非正的行跳过。
        """
        closes: dict[date, float] = {}
        for chunk_start, chunk_end in _year_chunks(start, end):
            df = self._fetch_retry(
                "fund_daily",
                ts_code=ts_code,
                start_date=_ymd(chunk_start),
                end_date=_ymd(chunk_end),
            )
            if df is None or df.empty:
                continue
            for _, row in df.iterrows():
                day = _to_date(row.get("trade_date"))
                value = _to_float(row.get("close"))
                if day is not None and value is not None and value > 0:
                    closes[day] = value
        return closes

    def fetch_etf_list_dates(self, ts_codes: Iterable[str]) -> dict[str, date]:
        """ETF 上市日（Tushare fund_basic，场内基金）。

        Args:
            ts_codes: 需要的 ETF 代码。

        Returns:
            {代码: 上市日}；上游没有上市日的代码不出现。
        """
        wanted = set(ts_codes)
        df = self._fetch_retry("fund_basic", market="E", fields="ts_code,list_date")
        out: dict[str, date] = {}
        if df is None or df.empty:
            return out
        for _, row in df.iterrows():
            code = str(row.get("ts_code") or "")
            day = _to_date(row.get("list_date"))
            if code in wanted and day is not None:
                out[code] = day
        return out

    def _fetch_retry(self, endpoint: str, **params: Any) -> Any:
        """带重试的 Tushare 调用：偶发超时不应让整段分组回补作废。

        Args:
            endpoint: 接口名。
            **params: 接口参数。

        Returns:
            DataFrame。

        Raises:
            最后一次尝试的异常（重试耗尽时原样上抛）。
        """
        for attempt in range(_OPTION_DAY_ATTEMPTS):
            try:
                return self._fetch(endpoint, **params)
            except Exception:  # noqa: BLE001
                if attempt == _OPTION_DAY_ATTEMPTS - 1:
                    raise
        return None

    def _fetch_day_with_retry(self, day: date) -> Any:
        """拉取某日期权行情，失败重试；仍失败时记入 ``failed_option_days`` 并跳过该日。

        逐日调用上千次时偶发超时不应让整段回补作废。

        Args:
            day: 交易日。

        Returns:
            DataFrame；连续失败时为 None。
        """
        for attempt in range(_OPTION_DAY_ATTEMPTS):
            try:
                return self._fetch("opt_daily", exchange="CFFEX", trade_date=_ymd(day))
            except Exception:  # noqa: BLE001
                if attempt == _OPTION_DAY_ATTEMPTS - 1:
                    self.failed_option_days.append(day)
        return None

    def _contract_delist_dates(self) -> dict[str, date]:
        """中金所期货合约 → 最后交易日（用于主力合约剩余天数）。"""
        if not hasattr(self, "_delist_cache"):
            df = self._fetch_retry(
                "fut_basic", exchange="CFFEX", fut_type="1", fields="ts_code,delist_date"
            )
            cache: dict[str, date] = {}
            if df is not None and not df.empty:
                for _, row in df.iterrows():
                    expiry = _to_date(row.get("delist_date"))
                    if expiry is not None:
                        cache[str(row.get("ts_code"))] = expiry
            self._delist_cache = cache
        return self._delist_cache

    def _option_contracts(self) -> dict[str, tuple[str, str]]:
        """中金所期权合约 → (C/P, 标的代码)。"""
        if not hasattr(self, "_option_cache"):
            df = self._fetch_retry("opt_basic", exchange="CFFEX", fields="ts_code,call_put,opt_code")
            cache: dict[str, tuple[str, str]] = {}
            if df is not None and not df.empty:
                for _, row in df.iterrows():
                    call_put = str(row.get("call_put") or "").upper()
                    if call_put in ("C", "P"):
                        cache[str(row.get("ts_code"))] = (call_put, str(row.get("opt_code") or ""))
            self._option_cache = cache
        return self._option_cache


class AkShareBondYieldClient(BaseDataClient):
    """AkShare 境内利率客户端：中国国债收益率与存款类机构质押式回购定盘利率。"""

    source_name = "akshare_bond_yield"

    @with_retry()
    def fetch_cgb10y(self, start: date) -> list[MarketIndicatorPoint]:
        """中国 10 年期与 2 年期国债收益率（%）。

        Args:
            start: 起始日期（含）。

        Returns:
            ``cgb10y`` / ``cgb2y`` 观测点（缺值的日期跳过）。
        """
        import akshare as ak

        self._log_request("bond_zh_us_rate", {"start_date": _ymd(start)})
        df: Any = ak.bond_zh_us_rate(start_date=_ymd(start))
        points: list[MarketIndicatorPoint] = []
        if df is None or df.empty:
            return points
        for _, row in df.iterrows():
            day = _to_date(row.get("日期"))
            if day is None or day < start:
                continue
            for column, code in (("中国国债收益率10年", "cgb10y"), ("中国国债收益率2年", "cgb2y")):
                value = _to_float(row.get(column))
                if value is not None:
                    points.append(MarketIndicatorPoint(code, day, value, "akshare"))
        return points

    def fetch_repo_rates(self, start: date, end: date) -> list[MarketIndicatorPoint]:
        """存款类机构质押式回购定盘利率 DR001 / DR007（%，repo_rate_hist，按年分段）。

        Args:
            start: 起始日（含）。
            end: 截止日（含）。

        Returns:
            ``dr001`` / ``dr007`` 观测点。
        """
        import akshare as ak

        points: list[MarketIndicatorPoint] = []
        for chunk_start, chunk_end in _year_chunks(start, end):
            params = {"start_date": _ymd(chunk_start), "end_date": _ymd(chunk_end)}
            self._log_request("repo_rate_hist", params)
            df: Any = _with_attempts(lambda p=params: ak.repo_rate_hist(**p))
            if df is None or df.empty:
                continue
            for _, row in df.iterrows():
                day = _to_date(row.get("date"))
                if day is None:
                    continue
                for column, code in _REPO_COLUMNS.items():
                    value = _to_float(row.get(column))
                    if value is not None:
                        points.append(MarketIndicatorPoint(code, day, value, "akshare"))
        return points


def _with_attempts(call: Any) -> Any:
    """按 ``_OPTION_DAY_ATTEMPTS`` 次数重试一次上游调用，耗尽时原样上抛最后一次异常。"""
    for attempt in range(_OPTION_DAY_ATTEMPTS):
        try:
            return call()
        except Exception:  # noqa: BLE001
            if attempt == _OPTION_DAY_ATTEMPTS - 1:
                raise
    return None


def option_trade_dates(calendar: Sequence[date], start: date, end: date) -> list[date]:
    """期权逐日拉取的交易日（只取区间内交易日，避免对休市日空调）。

    Args:
        calendar: 交易日历（升序）。
        start: 起始日（含）。
        end: 截止日（含）。

    Returns:
        交易日列表。
    """
    return [day for day in calendar if start <= day <= end]
