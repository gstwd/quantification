"""日频市场指标同步编排：按分组增量 / 回补拉取并幂等写入 market_indicator。

数据源优先级与降级在本服务决定，客户端只负责拉取与归一化：

- ``cgb10y``：AkShare（Tushare yc_cb 需单独权限，不作为来源）；
- ``margin`` / ``futures`` / ``options``：Tushare；
- ``money_market``：SHIBOR 取 Tushare，DR001 / DR007 取 AkShare；
- ``us_rates``：美债收益率取 Tushare，联邦基金目标利率上限取 FRED；
- ``fx``：Tushare（FXCM）；
- ``overseas_equity``：美股指数取 AkShare 新浪，VIX 取 CBOE；
- ``etf_flow``：Tushare 篮子宽基 ETF 份额与收盘价，按 ``domain/market_data/etf_flow`` 计算
  各分组净申购与份额市值（最近几个交易日篮子份额不齐时暂不出值，等下次同步补齐）。

海外分组（``OVERSEAS_GROUPS``）拉到的是美国日期，写库前按本地 ``trading_calendar`` 快照
对齐到 A 股交易日（每个交易日取原始日期严格早于它的最新一条，见
``domain/market_data/overseas``），只写入不晚于本次截止交易日的行；本地日历为空时抛
``TradingCalendarUnavailableError``。

上游失败只影响对应分组（记入 errors），已有数据不会被覆盖；同步最新数据从各分组已入库
的最新交易日次日拉起（海外分组按原始日期再往前多拉 ``_OVERSEAS_LOOKBACK_DAYS`` 天，
保证跨 A 股长假的观测能映射回来），回补 / 重建从分组的历史起点（``GROUP_EPOCH``）拉起。
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

from sqlalchemy.orm import Session

from quant_etf_api.domain.common.errors import describe_exception
from quant_etf_api.domain.common.trading_calendar import TradingCalendarUnavailableError
from quant_etf_api.domain.market_data.etf_flow import (
    BROAD_ETFS,
    RECENT_COMPLETE_DAYS,
    compute_flow_points,
    coverage_gaps,
)
from quant_etf_api.domain.market_data.indicators import (
    FUTURES_PRODUCTS,
    GROUP_EPOCH,
    MARKET_INDICATORS,
    OVERSEAS_GROUPS,
    MarketIndicatorPoint,
    codes_of_group,
)
from quant_etf_api.domain.market_data.overseas import align_to_cn_visible_day
from quant_etf_api.infra.clients.market_indicator_client import (
    AkShareBondYieldClient,
    TushareMarketIndicatorClient,
    option_trade_dates,
)
from quant_etf_api.infra.clients.overseas_client import OverseasMarketClient
from quant_etf_api.infra.db.repositories.index_daily_bar import IndexDailyBarRepository
from quant_etf_api.infra.db.repositories.market_indicator import MarketIndicatorRepository
from quant_etf_api.infra.trading_calendar import load_db_trading_days

logger = logging.getLogger(__name__)

# 分组拉取顺序（期权逐日调用最慢，放最后）
GROUP_ORDER: tuple[str, ...] = (
    "cgb10y",
    "money_market",
    "us_rates",
    "fx",
    "overseas_equity",
    "margin",
    "futures",
    "etf_flow",
    "options",
)
# 海外分组增量拉取时按原始日期多回看的自然日（覆盖 A 股最长休市）
_OVERSEAS_LOOKBACK_DAYS = 14
# 宽基 ETF 份额在本次起点前多拉的交易日数，作为首个输出日净申购的份额基准
_ETF_BASE_LOOKBACK_DAYS = 10


class MarketIndicatorService:
    """日频市场指标同步服务。"""

    def __init__(
        self,
        db: Session,
        tushare_client: TushareMarketIndicatorClient | None = None,
        akshare_client: AkShareBondYieldClient | None = None,
        overseas_client: OverseasMarketClient | None = None,
    ) -> None:
        """初始化。

        Args:
            db: 数据库会话。
            tushare_client: Tushare 客户端（测试可注入）。
            akshare_client: AkShare 境内利率客户端（测试可注入）。
            overseas_client: 海外行情客户端（测试可注入）。
        """
        self._db = db
        self._repo = MarketIndicatorRepository(db)
        self._tushare = tushare_client or TushareMarketIndicatorClient()
        self._akshare = akshare_client or AkShareBondYieldClient()
        self._overseas = overseas_client or OverseasMarketClient()

    def sync(
        self,
        end: date,
        *,
        partition_key: str | None = None,
        from_epoch: bool = False,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        """同步一个或全部分组。

        Args:
            end: 截止交易日（含）。
            partition_key: 指标代码；给出时只同步其所属分组。
            from_epoch: True 时从分组历史起点拉起（回补 / 重建）。
            overwrite: True 时覆盖已有值（重建）；False 时只补缺失。

        Returns:
            ``{"records", "errors", "sources", "ranges"}``。

        Raises:
            ValueError: 指标代码未知。
        """
        if partition_key is not None and partition_key not in MARKET_INDICATORS:
            raise ValueError(f"未知的市场指标: {partition_key}")
        groups = (
            [MARKET_INDICATORS[partition_key][2]]
            if partition_key is not None
            else list(GROUP_ORDER)
        )
        records = 0
        errors: list[str] = []
        sources: dict[str, int] = {}
        ranges: list[dict[str, Any]] = []
        for group in groups:
            start = self._start_of(group, from_epoch)
            if start > end:
                continue
            try:
                points = self._fetch(group, start, end)
                written = self._repo.upsert(points, overwrite=overwrite)
                self._db.commit()
            except Exception as exc:  # noqa: BLE001
                # 分组失败不影响其他分组，也不覆盖已有数据
                self._db.rollback()
                logger.warning("市场指标分组同步失败: group=%s", group, exc_info=True)
                errors.append(f"{group}: {describe_exception(exc)}")
                continue
            records += written
            failed_days = (
                getattr(self._tushare, "failed_option_days", None) if group == "options" else None
            )
            if failed_days:
                errors.append(
                    f"options: {len(failed_days)} 个交易日重试后仍拉取失败（首个 {failed_days[0]}），"
                    "其余交易日已写入，可再次执行回补"
                )
            for point in points:
                sources[point.source] = sources.get(point.source, 0) + 1
            ranges.append({"group": group, "start": start.isoformat(), "end": end.isoformat()})
        return {"records": records, "errors": errors, "sources": sources, "ranges": ranges}

    def _start_of(self, group: str, from_epoch: bool) -> date:
        """分组本次拉取的起点：历史起点，或已入库最新交易日的次日。"""
        epoch = GROUP_EPOCH[group]
        if from_epoch:
            return epoch
        codes = codes_of_group(group)
        latest = self._repo.latest_dates(codes)
        # 分组内有尚未入库的指标（如新加入分组的代码）时从历史起点拉起，否则它永远补不到历史
        if not latest or any(code not in latest for code in codes):
            return epoch
        # 取分组内最旧的最新日，保证各指标都追平
        return min(latest.values()) + timedelta(days=1)

    def _basis_points(
        self,
        product: str,
        fetched: list[MarketIndicatorPoint],
        start: date,
        end: date,
    ) -> list[MarketIndicatorPoint]:
        """用已入库的现货指数收盘计算基差与年化基差（%）。

        基差 = 期货主力收盘 / 现货收盘 − 1；年化基差 = 基差 × 365 / 主力合约剩余自然日
        （剩余天数为 0 的交割日不出年化值）。现货收盘缺失的交易日不出值。

        Args:
            product: 期货品种。
            fetched: 本次拉取的主力收盘与剩余天数。
            start: 起始日。
            end: 截止日。

        Returns:
            ``fut_<品种>_basis`` / ``fut_<品种>_basis_ann`` 观测点。
        """
        _continuous, spot = FUTURES_PRODUCTS[product]
        spot_close = {
            bar.trade_date: float(bar.close_price)
            for bar in IndexDailyBarRepository(self._db).find_by_code_date_range(spot, start, end)
            if bar.close_price
        }
        closes = {p.trade_date: p.value for p in fetched if p.indicator_code.endswith("_close")}
        dtes = {p.trade_date: p.value for p in fetched if p.indicator_code.endswith("_dte")}
        points: list[MarketIndicatorPoint] = []
        for day, future_close in sorted(closes.items()):
            base = spot_close.get(day)
            if not base:
                continue
            basis = (future_close / base - 1) * 100
            points.append(MarketIndicatorPoint(f"fut_{product}_basis", day, basis, "tushare"))
            dte = dtes.get(day)
            if dte:
                points.append(
                    MarketIndicatorPoint(
                        f"fut_{product}_basis_ann", day, basis * 365 / dte, "tushare"
                    )
                )
        return points

    def _fetch(self, group: str, start: date, end: date) -> list[MarketIndicatorPoint]:
        """按分组调用上游；海外分组对齐到 A 股可见交易日后只保留 [start, end] 内的行。"""
        if group in OVERSEAS_GROUPS:
            trading_days = load_db_trading_days(self._db)
            if not trading_days:
                raise TradingCalendarUnavailableError("本地交易日历快照为空，无法对齐海外数据")
            raw_start = start - timedelta(days=_OVERSEAS_LOOKBACK_DAYS)
            raw = self._fetch_overseas(group, raw_start, end)
            calendar = sorted(day for day in trading_days if raw_start <= day <= end)
            return [
                p for p in align_to_cn_visible_day(raw, calendar) if start <= p.trade_date <= end
            ]
        if group == "cgb10y":
            return [p for p in self._akshare.fetch_cgb10y(start) if p.trade_date <= end]
        if group == "money_market":
            return self._tushare.fetch_shibor(start, end) + self._akshare.fetch_repo_rates(
                start, end
            )
        if group == "margin":
            return self._tushare.fetch_margin(start, end)
        if group == "futures":
            points: list[MarketIndicatorPoint] = []
            for product in FUTURES_PRODUCTS:
                fetched = self._tushare.fetch_futures(product, start, end)
                points.extend(fetched)
                points.extend(self._basis_points(product, fetched, start, end))
            return points
        if group == "options":
            calendar = IndexDailyBarRepository(self._db).find_all_trading_dates(start, end)
            return self._tushare.fetch_option_pcr(option_trade_dates(calendar, start, end))
        if group == "etf_flow":
            return self._etf_flow_points(start, end)
        raise ValueError(f"未知的市场指标分组: {group}")

    def _etf_flow_points(self, start: date, end: date) -> list[MarketIndicatorPoint]:
        """拉取篮子 ETF 份额与收盘价，计算各分组净申购与份额市值。

        在起点前多拉 ``_ETF_BASE_LOOKBACK_DAYS`` 个交易日的份额作基准；窗口内上市的 ETF
        （上市日晚于窗口首日）首日份额计为流入。

        Args:
            start: 输出起点（含）。
            end: 截止交易日（含）。

        Returns:
            ``etf_flow_*`` / ``etf_mv_*`` 观测点。

        Raises:
            TradingCalendarUnavailableError: 本地交易日历快照为空。
            RuntimeError: 某只 ETF 在窗口内某个自然年的份额或收盘覆盖率不足（上游缺数），
                按上一份额结转会把缺口期申赎错记到恢复日，整组本次不写入。
        """
        trading_days = load_db_trading_days(self._db)
        if not trading_days:
            raise TradingCalendarUnavailableError("本地交易日历快照为空，无法计算 ETF 净申购")
        calendar = sorted(day for day in trading_days if day <= end)
        before = [day for day in calendar if day < start][-_ETF_BASE_LOOKBACK_DAYS:]
        window = before + [day for day in calendar if day >= start]
        if not window:
            return []
        window_start = window[0]
        list_dates = self._tushare.fetch_etf_list_dates(BROAD_ETFS)
        shares: dict[str, dict[date, float]] = {}
        closes: dict[str, dict[date, float]] = {}
        # 最近几个交易日由 compute_flow_points 的“份额齐全才出值”规则处理，不参与覆盖率检查
        checked_days = window[:-RECENT_COMPLETE_DAYS]
        gaps: list[str] = []
        for code in BROAD_ETFS:
            shares[code] = self._tushare.fetch_etf_shares(code, window_start, end)
            closes[code] = self._tushare.fetch_etf_closes(code, window_start, end)
            since = max(list_dates.get(code, window_start), window_start)
            for kind, series in (("份额", shares[code]), ("收盘", closes[code])):
                gaps.extend(
                    f"{code} {year} 年{kind} {got}/{expected}"
                    for year, expected, got in coverage_gaps(series, checked_days, since)
                )
        if gaps:
            raise RuntimeError(
                "宽基 ETF 上游数据不完整，本次不写入（可稍后重试）：" + "；".join(gaps)
            )
        listed = frozenset(code for code, day in list_dates.items() if day > window_start)
        return compute_flow_points(shares, closes, window, start, listed_in_window=listed)

    def _fetch_overseas(self, group: str, start: date, end: date) -> list[MarketIndicatorPoint]:
        """按分组调用海外上游（返回美国日期，未对齐）。"""
        if group == "us_rates":
            points = self._tushare.fetch_us_yields(start, end)
            return points + [
                p for p in self._overseas.fetch_fed_upper(start) if p.trade_date <= end
            ]
        if group == "fx":
            return self._tushare.fetch_fx(start, end)
        if group == "overseas_equity":
            points = self._overseas.fetch_us_indexes(start) + self._overseas.fetch_vix(start)
            return [p for p in points if p.trade_date <= end]
        raise ValueError(f"未知的海外市场指标分组: {group}")
