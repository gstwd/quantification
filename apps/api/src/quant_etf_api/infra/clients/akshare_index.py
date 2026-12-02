from __future__ import annotations

import bisect
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeoutError
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import akshare as ak

from quant_etf_api.infra.clients.base import BaseDataClient, HealthStatus
from quant_etf_api.infra.clients.index_daily_common import (
    IndexDailyBar,
    _build_index_bars,
    _index_code_to_market_symbol,
    _ohlc_missing_ratio,  # noqa: F401  # 兼容旧测试导入的共享助手
    _parse_bar_date,  # noqa: F401  # 兼容旧测试导入的共享助手
    incremental_start_date,
    ohlc_missing_count,
)
from quant_etf_api.infra.clients.retry_decorator import with_retry

# 东方财富 API 调用超时上限（秒），防止代理/网络问题导致长时间阻塞
_EM_API_TIMEOUT = 5

# 东方财富通用指数接口超时上限（秒）：首次调用需拉取全市场指数→市场编号映射，耗时更长
_ZH_A_HIST_TIMEOUT = 15

# 各源全量历史默认起始/结束哨兵（口径差异见各源注释，统一命名便于追踪）：
# - 腾讯: start/end 传空串，由上游自动返回最早/最新；
# - 中证: 20100101 起点（官网接口请求更早日期会额外返回 1990-01-01 基期伪行，故保持 2010）；
# - 东方财富（含通用接口）: 19700101 起点 + 20500101 终点哨兵，实际按指数上市时间返回。
_FULL_HISTORY_START_EM = "19700101"
_FULL_HISTORY_START_CSI = "20100101"
_FULL_HISTORY_END = "20500101"

# 上游成交量/成交额换算到入库口径（手、元）的乘数，按 tushare 同日数据实测：
# - 中证官网、新浪成交量单位为股，÷100 换算为手；
# - 中证官网成交金额单位为亿元，×1e8 换算为元；
# - 腾讯、东方财富成交量本身为手，东方财富成交额本身为元，无需换算。
_SHARES_TO_LOTS = 0.01
_YI_TO_YUAN = 1e8

# 模块级共享线程池：超时保护的东财调用复用线程，避免每次调用新建线程池
_EM_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="akshare-em")


@dataclass
class IndexValuation:
    """指数估值数据结构（PE/PB 及历史分位）。"""

    trade_date: date
    pe: float | None
    pe_percentile: float | None
    pb: float | None
    pb_percentile: float | None
    dividend_yield: float | None
    source: str = "akshare"


def _calc_percentile(data: list[tuple[date, float]]) -> dict[date, float]:
    """按统一口径计算每个交易日的历史百分位（含当日）。

    百分位 = rank / (n - 1) * 100：
    - 样本为截至当日（含当日）的全部有效值，不使用未来数据（无前视偏差）；
    - rank 为 0-based 排名（≤ 当日值的数量 - 1，并列值计入自身），
      当日为历史最高时 = 100，最低时 = 0；
    - 首个交易日（n == 1）无历史可比，返回 50.0 作为中性占位。

    Args:
        data: 按日期升序排列的 (date, value) 列表。

    Returns:
        {date: 百分位} 映射，仅包含 data 中出现的日期。
    """
    sorted_values: list[float] = []
    result: dict[date, float] = {}
    for d, val in data:
        bisect.insort(sorted_values, val)
        n = len(sorted_values)
        if n <= 1:
            result[d] = 50.0
            continue
        rank = bisect.bisect_right(sorted_values, val) - 1
        result[d] = round(rank / (n - 1) * 100, 2)
    return result


# AkShare stock_zh_index_hist_csindex 在官网返回空数据时抛出的 ValueError 片段
_CSINDEX_EMPTY_MARKER = "Expected axis has 0 elements"

_INDEX_NAME_CACHE: dict[str, str] | None = None
_EM_INDEX_NAME_CACHE: dict[str, str] | None = None


class AkShareIndexClient(BaseDataClient):
    """指数行情与估值客户端（基于 AkShare SDK）。

    封装三层数据源降级策略：
    - 日线：腾讯源 → 中证指数官网 → 东方财富 → 东方财富通用 → 新浪
    - 估值：乐股乐源 → 中证指数官网
    - 名称：聚宽 → 中证指数官网 → 东方财富
    """

    source_name = "akshare_index"

    # ------------------------------------------------------------------
    # 指数名称查询
    # ------------------------------------------------------------------

    @staticmethod
    def _call_with_timeout(fn, timeout: int = _EM_API_TIMEOUT):
        """在独立线程中执行函数，超时则抛出 TimeoutError。

        用于包装东方财富 API 调用，防止代理/网络问题导致长时间阻塞。
        使用模块级共享线程池 _EM_EXECUTOR，避免每次调用新建线程；
        超时后仅放弃等待并取消 future（线程无法强制终止，但不再阻塞调用方）。

        Args:
            fn: 无参可调用对象
            timeout: 超时秒数

        Returns:
            函数返回值

        Raises:
            TimeoutError: 执行超时
        """
        future = _EM_EXECUTOR.submit(fn)
        try:
            return future.result(timeout=timeout)
        except FutureTimeoutError:
            future.cancel()
            raise

    def _fetch_index_name_from_csi(self, index_code: str) -> str | None:
        """通过中证指数官网查询指数中文名称。

        拉取近期历史数据，从返回的"指数中文全称"列提取名称。
        中证指数官网覆盖所有中证系指数（含 930/931/932 自定义指数）。

        Args:
            index_code: 指数代码，如 '931743'

        Returns:
            指数中文全称；失败时返回 None
        """
        endpoint = "stock_zh_index_hist_csindex"
        self._log_request(endpoint, {"index_code": index_code, "purpose": "name_lookup"})
        start = time.perf_counter()
        try:
            # 拉取近期数据确保覆盖最近交易日（用昨天避免当天数据未更新）
            yesterday = (date.today() - timedelta(days=1)).strftime("%Y%m%d")
            df = ak.stock_zh_index_hist_csindex(
                symbol=index_code, start_date="20200101", end_date=yesterday
            )
            elapsed = (time.perf_counter() - start) * 1000
            if df is not None and len(df) > 0 and "指数中文全称" in df.columns:
                name = str(df.iloc[-1]["指数中文全称"])
                self._log_response(endpoint, 1, elapsed)
                return name
            self._log_response(endpoint, 0, elapsed)
            return None
        except Exception as e:
            elapsed = (time.perf_counter() - start) * 1000
            self._log_error(endpoint, e, elapsed)
            return None

    def _load_em_index_names(self) -> dict[str, str]:
        """从东方财富加载全量指数名称映射（备用源）。

        ak.stock_zh_index_spot_em 返回实时行情快照，包含代码和名称列。
        调用受 _EM_API_TIMEOUT 超时保护，结果缓存在模块级变量中。

        Returns:
            index_code → display_name 映射字典；失败或超时时返回空字典
        """
        global _EM_INDEX_NAME_CACHE
        if _EM_INDEX_NAME_CACHE is not None:
            return _EM_INDEX_NAME_CACHE

        endpoint = "stock_zh_index_spot_em"
        self._log_request(endpoint, {})
        start = time.perf_counter()
        try:
            df = self._call_with_timeout(lambda: ak.stock_zh_index_spot_em())
            _EM_INDEX_NAME_CACHE = dict(zip(df["代码"], df["名称"]))
            elapsed = (time.perf_counter() - start) * 1000
            self._log_response(endpoint, len(_EM_INDEX_NAME_CACHE), elapsed)
        except FutureTimeoutError:
            elapsed = (time.perf_counter() - start) * 1000
            self._log_error(
                endpoint, TimeoutError(f"东方财富 API 超时（{_EM_API_TIMEOUT}s）"), elapsed
            )
            _EM_INDEX_NAME_CACHE = {}
        except Exception as e:
            elapsed = (time.perf_counter() - start) * 1000
            self._log_error(endpoint, e, elapsed)
            _EM_INDEX_NAME_CACHE = {}
        return _EM_INDEX_NAME_CACHE

    def fetch_index_name(self, index_code: str) -> str | None:
        """根据指数代码查询中文名称。

        三级降级策略：
        1. 聚宽 index_stock_info（覆盖主流宽基指数，进程级缓存）
        2. 中证指数官网 stock_zh_index_hist_csindex（覆盖所有中证指数）
        3. 东方财富 stock_zh_index_spot_em（最终兜底，5 秒超时保护）

        Args:
            index_code: 指数代码，如 '000300'、'931743'

        Returns:
            指数中文名称（如 '沪深300'），未找到时返回 None
        """
        global _INDEX_NAME_CACHE
        if _INDEX_NAME_CACHE is None:
            endpoint = "index_stock_info"
            self._log_request(endpoint, {})
            start = time.perf_counter()
            try:
                df = ak.index_stock_info()
                _INDEX_NAME_CACHE = dict(zip(df["index_code"], df["display_name"]))
                elapsed = (time.perf_counter() - start) * 1000
                self._log_response(endpoint, len(_INDEX_NAME_CACHE), elapsed)
            except Exception as e:
                elapsed = (time.perf_counter() - start) * 1000
                self._log_error(endpoint, e, elapsed)
                _INDEX_NAME_CACHE = {}

        name = _INDEX_NAME_CACHE.get(index_code)
        if name is not None:
            return name

        # 聚宽源未命中，尝试中证指数官网
        name = self._fetch_index_name_from_csi(index_code)
        if name is not None:
            return name

        # 中证官网未命中，尝试东方财富备用源
        em_names = self._load_em_index_names()
        return em_names.get(index_code)

    def find_index_code_by_name(self, name: str) -> str | None:
        """根据指数名称反查指数代码。

        对输入名称去除常见后缀（如 '指数'、'(价格)'）后进行模糊匹配。
        依次搜索聚宽源和东方财富备用源的名称缓存。

        Args:
            name: 指数名称，如 '沪深300指数' 或 '创业板指数(价格)'

        Returns:
            匹配到的指数代码，未找到时返回 None
        """
        global _INDEX_NAME_CACHE
        if _INDEX_NAME_CACHE is None:
            self.fetch_index_name("000001")

        import re

        cleaned = re.sub(r"[（(].*?[）)]", "", name).replace("指数", "").strip()
        if not cleaned:
            return None

        # 构建合并后的名称→代码映射（聚宽优先，东方财富补充）
        merged: dict[str, str] = {}
        if _INDEX_NAME_CACHE:
            merged.update(_INDEX_NAME_CACHE)
        em_names = self._load_em_index_names()
        for code, display_name in em_names.items():
            if code not in merged:
                merged[code] = display_name

        for code, display_name in merged.items():
            if display_name == cleaned or display_name == name:
                return code

        for code, display_name in merged.items():
            if cleaned in display_name or display_name in cleaned:
                return code

        return None

    # ------------------------------------------------------------------
    # 指数日线
    # ------------------------------------------------------------------

    @with_retry()
    def _fetch_index_daily_csi(
        self,
        index_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[IndexDailyBar]:
        """通过中证指数官网拉取指数日线（备用源）。

        使用 ak.stock_zh_index_hist_csindex，覆盖所有中证指数
        （含 930/931/932 自定义指数），同时返回 PE 估值数据。
        直接使用指数代码（无 sh/sz 前缀）。成交量单位为股、成交金额单位为亿元，
        入库前换算为手、元。

        Args:
            index_code: 指数代码，如 931743
            start_date: 起始日 'YYYYMMDD'，None 表示 20100101
            end_date: 结束日 'YYYYMMDD'，None 表示今天

        Returns:
            按日期升序排列的日线数据列表
        """
        endpoint = "stock_zh_index_hist_csindex"
        self._log_request(endpoint, {"index_code": index_code})
        start = time.perf_counter()
        try:
            df = ak.stock_zh_index_hist_csindex(
                symbol=index_code,
                start_date=start_date or _FULL_HISTORY_START_CSI,
                end_date=end_date or date.today().strftime("%Y%m%d"),
            )
            bars = _build_index_bars(
                df,
                date_col="日期",
                open_col="开盘",
                close_col="收盘",
                high_col="最高",
                low_col="最低",
                volume_col="成交量",
                amount_col="成交金额",
                start_date=start_date,
                end_date=end_date,
                volume_scale=_SHARES_TO_LOTS,
                amount_scale=_YI_TO_YUAN,
            )
            elapsed = (time.perf_counter() - start) * 1000
            self._log_response(endpoint, len(bars), elapsed)
            return bars
        except Exception as e:
            elapsed = (time.perf_counter() - start) * 1000
            self._log_error(endpoint, e, elapsed)
            raise

    def _fetch_index_daily_em(
        self,
        index_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[IndexDailyBar]:
        """通过东方财富源拉取指数日线（备用源）。

        ak.stock_zh_index_daily_em 要求 symbol 带市场前缀（sz/sh/csi/bj），
        传纯代码会直接返回空 DataFrame（历史缺陷：原实现传纯代码导致本源恒空），
        此处通过 index_code_id_map_em() 解析市场编号后组装前缀；
        解析失败时返回空列表，交由通用接口 index_zh_a_hist 兜底。
        调用受 _EM_API_TIMEOUT 超时保护；不叠加 with_retry，因为超时后线程仍可能
        在运行，重试会叠加并发请求，降级链本身已提供容错。

        Args:
            index_code: 指数代码，如 931743
            start_date: 起始日 'YYYYMMDD'，None 表示最早
            end_date: 结束日 'YYYYMMDD'，None 表示最新

        Returns:
            按日期升序排列的日线数据列表
        """
        endpoint = "stock_zh_index_daily_em"
        self._log_request(endpoint, {"index_code": index_code})
        start = time.perf_counter()
        symbol = self._em_market_symbol(index_code)
        if symbol is None:
            # 无法解析市场编号时跳过本源，交由通用接口 index_zh_a_hist 兜底
            self._logger.info("指数 %s 无法解析东方财富市场编号，跳过 %s", index_code, endpoint)
            return []
        try:
            df = self._call_with_timeout(
                lambda: ak.stock_zh_index_daily_em(
                    symbol=symbol,
                    start_date=start_date or _FULL_HISTORY_START_EM,
                    end_date=end_date or _FULL_HISTORY_END,
                )
            )
            bars = _build_index_bars(
                df,
                date_col="date",
                open_col="open",
                close_col="close",
                high_col="high",
                low_col="low",
                volume_col="volume",
                amount_col="amount",
                start_date=start_date,
                end_date=end_date,
            )
            elapsed = (time.perf_counter() - start) * 1000
            self._log_response(endpoint, len(bars), elapsed)
            return bars
        except FutureTimeoutError:
            elapsed = (time.perf_counter() - start) * 1000
            self._log_error(
                endpoint,
                TimeoutError(f"东方财富日线 API 超时（{_EM_API_TIMEOUT}s）"),
                elapsed,
            )
            raise
        except Exception as e:
            elapsed = (time.perf_counter() - start) * 1000
            self._log_error(endpoint, e, elapsed)
            raise

    @staticmethod
    def _em_market_symbol(index_code: str) -> str | None:
        """将 index_code 解析为东方财富 stock_zh_index_daily_em 所需的市场前缀代码。

        东方财富 kline 接口要求 symbol 带市场前缀（sz/sh/csi/bj），
        市场编号通过 akshare 的 index_code_id_map_em() 映射获取（进程级缓存）。

        Args:
            index_code: 指数代码，如 '000300'。

        Returns:
            带市场前缀的 symbol，如 'sh000300'；无法解析时返回 None。
        """
        try:
            market_map = ak.index_code_id_map_em()
        except Exception:
            return None
        market_id = market_map.get(index_code)
        if market_id is None:
            return None
        prefix = {0: "sz", 1: "sh", 2: "csi"}.get(int(market_id))
        if prefix is None:
            return None
        return f"{prefix}{index_code}"

    @with_retry()
    def _fetch_index_daily_tx(
        self,
        index_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[IndexDailyBar]:
        """通过腾讯源拉取指数日线（主源）。

        ak.stock_zh_index_daily_tx 支持服务端日期过滤，返回 date/OHLC/amount 列，
        其中 amount 实为成交量（单位手，与 tushare vol 逐日相等），本源无成交额（补 0）；
        全量历史按年分页请求，拉全量较慢，限定期望日期范围时单请求即可返回。

        Args:
            index_code: 指数代码，如 000300
            start_date: 起始日 'YYYYMMDD'，None 表示最早
            end_date: 结束日 'YYYYMMDD'，None 表示最新

        Returns:
            按日期升序排列的日线数据列表
        """
        endpoint = "stock_zh_index_daily_tx"
        symbol = _index_code_to_market_symbol(index_code)
        self._log_request(endpoint, {"index_code": index_code, "symbol": symbol})
        start = time.perf_counter()
        try:
            df = ak.stock_zh_index_daily_tx(
                symbol=symbol, start_date=start_date or "", end_date=end_date or ""
            )
            bars = _build_index_bars(
                df,
                date_col="date",
                open_col="open",
                close_col="close",
                high_col="high",
                low_col="low",
                volume_col="amount",
                start_date=start_date,
                end_date=end_date,
            )
            elapsed = (time.perf_counter() - start) * 1000
            self._log_response(endpoint, len(bars), elapsed)
            return bars
        except Exception as e:
            elapsed = (time.perf_counter() - start) * 1000
            self._log_error(endpoint, e, elapsed)
            raise

    def _fetch_index_daily_zh_a_hist(
        self,
        index_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[IndexDailyBar]:
        """通过东方财富通用接口 index_zh_a_hist 拉取指数日线（东财第二源）。

        通用接口接受纯指数代码，内部通过指数→市场编号映射自动解析交易所归属，
        覆盖东财全市场指数（含深证 399xxx 与中证系），返回列含涨跌幅/换手率。
        注意：接口内部始终拉取全量再按日期切片，且首次调用需拉取全市场映射，
        故超时上限放宽到 _ZH_A_HIST_TIMEOUT。

        Args:
            index_code: 指数代码，如 399001
            start_date: 起始日 'YYYYMMDD'，None 表示 19700101
            end_date: 结束日 'YYYYMMDD'，None 表示 22220101

        Returns:
            按日期升序排列的日线数据列表
        """
        endpoint = "index_zh_a_hist"
        self._log_request(endpoint, {"index_code": index_code})
        start = time.perf_counter()
        try:
            df = self._call_with_timeout(
                lambda: ak.index_zh_a_hist(
                    symbol=index_code,
                    period="daily",
                    start_date=start_date or _FULL_HISTORY_START_EM,
                    end_date=end_date or _FULL_HISTORY_END,
                ),
                timeout=_ZH_A_HIST_TIMEOUT,
            )
            bars = _build_index_bars(
                df,
                date_col="日期",
                open_col="开盘",
                close_col="收盘",
                high_col="最高",
                low_col="最低",
                volume_col="成交量",
                amount_col="成交额",
                start_date=start_date,
                end_date=end_date,
            )
            elapsed = (time.perf_counter() - start) * 1000
            self._log_response(endpoint, len(bars), elapsed)
            return bars
        except FutureTimeoutError:
            elapsed = (time.perf_counter() - start) * 1000
            self._log_error(
                endpoint,
                TimeoutError(f"东方财富通用接口超时（{_ZH_A_HIST_TIMEOUT}s）"),
                elapsed,
            )
            raise
        except Exception as e:
            elapsed = (time.perf_counter() - start) * 1000
            self._log_error(endpoint, e, elapsed)
            raise

    @with_retry()
    def _fetch_index_daily_sina(
        self,
        index_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[IndexDailyBar]:
        """通过新浪源拉取指数日线（最后兜底）。

        ak.stock_zh_index_daily 无日期参数，始终返回全量历史（本地过滤）；
        深证指数（399xxx）覆盖好且全量拉取快（约 0.5s），但无成交额列（补 0），
        成交量单位为股（入库前换算为手），且上游对大量抓取有封 IP 风险，
        仅作为其他源全部失败时的兜底。

        Args:
            index_code: 指数代码，如 399001
            start_date: 起始日 'YYYYMMDD'，本地过滤
            end_date: 结束日 'YYYYMMDD'，本地过滤

        Returns:
            按日期升序排列的日线数据列表
        """
        endpoint = "stock_zh_index_daily"
        symbol = _index_code_to_market_symbol(index_code)
        self._log_request(endpoint, {"index_code": index_code, "symbol": symbol})
        start = time.perf_counter()
        try:
            df = ak.stock_zh_index_daily(symbol=symbol)
            bars = _build_index_bars(
                df,
                date_col="date",
                open_col="open",
                close_col="close",
                high_col="high",
                low_col="low",
                volume_col="volume",
                start_date=start_date,
                end_date=end_date,
                volume_scale=_SHARES_TO_LOTS,
            )
            elapsed = (time.perf_counter() - start) * 1000
            self._log_response(endpoint, len(bars), elapsed)
            return bars
        except Exception as e:
            elapsed = (time.perf_counter() - start) * 1000
            self._log_error(endpoint, e, elapsed)
            raise

    def fetch_index_daily(
        self,
        index_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[IndexDailyBar]:
        """拉取指数日线 OHLCV 数据。

        五级降级策略（按覆盖范围与数据完整度排序）：
        1. 腾讯源 stock_zh_index_daily_tx（主源，支持服务端日期过滤）
        2. 中证指数官网 stock_zh_index_hist_csindex（中证系全覆盖，含 930/931/932 自定义指数）
        3. 东方财富 stock_zh_index_daily_em（带市场前缀，含成交量/成交额，5 秒超时保护）
        4. 东方财富通用接口 index_zh_a_hist（纯代码自动解析市场，覆盖最全）
        5. 新浪 stock_zh_index_daily（最后兜底，无成交额、全量拉取、有封 IP 风险）

        OHLC 完整性采用严格口径（与 IngestService 多源切换一致）：
        - 请求窗口内开盘/最高/最低/收盘任一缺失（含 NaN、非正值）即视为数据源不合格；
        - 任一源返回空数据或不合格时继续降级到下一源；
        - 首个 OHLC 完全完整的数据源直接采用；
        - 若所有源均不完整，回退 OHLC 完整交易日最多的数据源并告警，同分保持降级顺序。
          按完整日数而非缺失日数比较，是因为各源历史起点不同（中证官网自 2010 年起），
          只比缺失日数会让历史更短的源胜出；
        - 全部源失败时抛出最后一个源的异常。

        Args:
            index_code: 指数代码，如 000300
            start_date: 起始日 'YYYYMMDD'，None 表示最早
            end_date: 结束日 'YYYYMMDD'，None 表示最新

        Returns:
            按日期升序排列的日线数据列表
        """
        sources = [
            ("腾讯源", self._fetch_index_daily_tx),
            ("中证指数官网", self._fetch_index_daily_csi),
            ("东方财富", self._fetch_index_daily_em),
            ("东方财富通用", self._fetch_index_daily_zh_a_hist),
            ("新浪", self._fetch_index_daily_sina),
        ]
        last_error: Exception | None = None
        best_source: str | None = None
        best_bars: list[IndexDailyBar] | None = None
        best_missing = -1
        best_valid = -1
        for source_name, fetcher in sources:
            try:
                bars = fetcher(index_code, start_date, end_date)
            except Exception as e:
                last_error = e
                self._logger.info(
                    "指数 %s 日线源 %s 拉取失败，降级到下一源: %s",
                    index_code,
                    source_name,
                    e,
                )
                continue
            if not bars:
                self._logger.info(
                    "指数 %s 日线源 %s 返回空数据，降级到下一源", index_code, source_name
                )
                continue
            missing = ohlc_missing_count(bars)
            if missing > 0:
                # 数据不完整（如官方源部分历史区间仅收盘价）：记录完整日最多者作为兜底并继续降级
                valid = len(bars) - missing
                if best_bars is None or valid > best_valid:
                    best_source = source_name
                    best_bars = bars
                    best_missing = missing
                    best_valid = valid
                self._logger.warning(
                    "指数 %s 日线源 %s OHLC 缺失 %d 日，视为不合格，继续降级",
                    index_code,
                    source_name,
                    missing,
                )
                continue
            self._logger.info(
                "指数 %s 日线最终由 %s 提供，共 %d 条",
                index_code,
                source_name,
                len(bars),
            )
            return bars
        if best_bars is not None:
            self._logger.warning(
                "指数 %s 所有日线源 OHLC 均不完整，回退到完整日最多的数据源 %s（缺失 %d 日，共 %d 条）",
                index_code,
                best_source,
                best_missing,
                len(best_bars),
            )
            return best_bars
        if last_error is not None:
            raise last_error
        return []

    def fetch_index_daily_since(self, index_code: str, since_date: date) -> list[IndexDailyBar]:
        """增量拉取指数日线：仅拉取 since_date 之前的缓冲窗口到最新。

        直接以 since_date 为起点会导致起点 bar 的 prev_close/change_pct 缺失，
        因此向前回退 _INCREMENTAL_BUFFER_DAYS 个自然日（覆盖节假日/周末断档），
        调用方按自身口径过滤（如 trade_date > since_date）即可丢弃缓冲行。

        Args:
            index_code: 指数代码，如 000300
            since_date: 起始日期（不含，即仅拉取该日之后的数据）

        Returns:
            按日期升序排列的日线数据列表（含缓冲窗口内的历史行）
        """
        start = incremental_start_date(since_date)
        return self.fetch_index_daily(index_code, start_date=start.strftime("%Y%m%d"))

    # ------------------------------------------------------------------
    # 指数估值 PE/PB
    # ------------------------------------------------------------------

    def _fetch_index_valuation_csi(self, index_code: str) -> list[IndexValuation]:
        """通过中证指数官网日线数据提取 PE 估值。

        中证指数官网的 stock_zh_index_hist_csindex 在日线数据中附带
        "动态市盈率" 列，可用于所有中证系指数的估值计算。
        对历史 PE 值计算滚动百分位。

        Args:
            index_code: 指数代码

        Returns:
            按日期升序排列的估值数据列表；官网未覆盖或无 PE 列时返回空列表

        Raises:
            Exception: 请求或解析失败时抛出原始异常。调用方据此区分"上游没有数据"
                与"请求失败"，修复缺口不会把请求失败的日期登记为上游缺失。
        """
        endpoint = "stock_zh_index_hist_csindex"
        self._log_request(endpoint, {"index_code": index_code, "purpose": "valuation"})
        start = time.perf_counter()
        try:
            yesterday = (date.today() - timedelta(days=1)).strftime("%Y%m%d")
            df = ak.stock_zh_index_hist_csindex(
                symbol=index_code,
                start_date="20100101",
                end_date=yesterday,
            )
            if df is None or len(df) == 0:
                elapsed = (time.perf_counter() - start) * 1000
                self._log_response(endpoint, 0, elapsed)
                return []

            # 中证指数官网 PE 列名可能为"滚动市盈率"或"动态市盈率"（依 AkShare 版本而异）
            pe_col = (
                "滚动市盈率"
                if "滚动市盈率" in df.columns
                else ("动态市盈率" if "动态市盈率" in df.columns else None)
            )
            if pe_col is None:
                elapsed = (time.perf_counter() - start) * 1000
                self._log_response(endpoint, 0, elapsed)
                return []

            pe_values: list[tuple[date, float]] = []
            for _, row in df.iterrows():
                d = row["日期"]
                if isinstance(d, str):
                    d = datetime.strptime(d, "%Y-%m-%d").date()
                pe_val = row.get(pe_col)
                if pe_val is not None:
                    try:
                        pe_val_f = float(pe_val)
                        if pe_val_f > 0:
                            pe_values.append((d, pe_val_f))
                    except (ValueError, TypeError):
                        pass

            pe_values.sort(key=lambda x: x[0])

            # 计算历史百分位
            pe_percentile_map = _calc_percentile(pe_values)

            results: list[IndexValuation] = []
            for d, pe in pe_values:
                results.append(
                    IndexValuation(
                        trade_date=d,
                        pe=pe,
                        pe_percentile=pe_percentile_map.get(d),
                        pb=None,
                        pb_percentile=None,
                        dividend_yield=None,
                        source="csindex",
                    )
                )

            elapsed = (time.perf_counter() - start) * 1000
            self._log_response(endpoint, len(results), elapsed)
            return results
        except ValueError as e:
            elapsed = (time.perf_counter() - start) * 1000
            if _CSINDEX_EMPTY_MARKER in str(e):
                # 官网对未覆盖的指数返回空列表，AkShare 给 0 行表设 16 个列名时抛出
                # Length mismatch：这是"上游没有该指数"，按空结果处理
                self._log_response(endpoint, 0, elapsed)
                return []
            self._log_error(endpoint, e, elapsed)
            raise
        except Exception as e:
            elapsed = (time.perf_counter() - start) * 1000
            self._log_error(endpoint, e, elapsed)
            raise

    def fetch_index_valuation(self, index_code: str) -> list[IndexValuation]:
        """拉取指数 PE 估值历史数据（中证指数官网单一来源）。

        PE 取中证官网日线附带的滚动市盈率，百分位按拉取到的全量历史逐日滚动计算；
        官网不提供 PB，结果中 PB 与 PB 百分位为空。乐咕乐股接口只返回月度样本且
        网页经常 504，不能作为日频估值来源，故不再接入。

        Args:
            index_code: 指数代码

        Returns:
            按日期升序排列的估值数据列表；官网未覆盖（如国证/深证系指数）时为空列表
        """
        return self._fetch_index_valuation_csi(index_code)

    # ------------------------------------------------------------------
    # 健康检测
    # ------------------------------------------------------------------

    def health_check(self) -> HealthStatus:
        """通过拉取上证指数最近数据检测连通性。"""
        try:
            start = time.perf_counter()
            # 只拉最近一周，避免健康检查触发全量历史拉取（腾讯全量按年分页较慢）
            start_date = (date.today() - timedelta(days=7)).strftime("%Y%m%d")
            bars = self.fetch_index_daily("000001", start_date=start_date)
            elapsed = (time.perf_counter() - start) * 1000
            ok = len(bars) > 0
            return HealthStatus(
                healthy=ok,
                message="AkShare 指数接口可达" if ok else "AkShare 指数接口返回空数据",
                latency_ms=elapsed,
            )
        except Exception as e:
            return HealthStatus(healthy=False, message=str(e))
