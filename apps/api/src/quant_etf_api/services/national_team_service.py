"""国家队动向（宽基 ETF 资金代理）只读分析：累计净申购、加减仓波段与机构持有量估算。

数据全部来自已入库的 ``market_indicator``（``etf_flow`` 分组）与 ``etf_holder_structure``，
未同步时返回空结果，不触发拉取或入队。计算规则在 ``domain/market_data/etf_flow``。

ETF 申购里也有保险、券商自营、套利盘与散户，这里的结果是国家队动向的代理指标，不能当作
确认的国家队买卖；披露锚点只到半年度，期间的持仓量是估算值。
"""

from __future__ import annotations

from datetime import date
from typing import Any, cast

from sqlalchemy.orm import Session

from quant_etf_api.domain.market_data.etf_flow import (
    BROAD_ETFS,
    ETF_BUCKETS,
    TOTAL_BUCKET,
    all_buckets,
    anchor_values,
    bucket_label,
    cumulative,
    estimate_institutional,
    flow_code,
    latest_due_period,
    map_anchor_days,
    mv_code,
    zigzag_waves,
)
from quant_etf_api.infra.db.repositories.etf_holder import EtfHolderStructureRepository
from quant_etf_api.infra.db.repositories.index_daily_bar import IndexDailyBarRepository
from quant_etf_api.infra.db.repositories.market_indicator import MarketIndicatorRepository
from quant_etf_api.infra.time import today_cn

#: 读取全量序列的起点（早于 ``etf_flow`` 分组历史起点）
_SERIES_EPOCH = date(2014, 1, 1)
#: 叠加展示的基准指数
_BENCHMARK_CODE = "000300"
#: 缺省波段阈值（亿元）
DEFAULT_WAVE_THRESHOLD = 400.0


def _window_sum(series: list[tuple[date, float]], days: int) -> float | None:
    """序列最后 days 个观测之和；观测不足时为 None。"""
    if len(series) < days:
        return None
    return sum(value for _day, value in series[-days:])


def _percentile_rank(values: list[float], target: float) -> float:
    """target 在 values 中的百分位（严格小于它的比例，0–100）。"""
    if not values:
        return 0.0
    return sum(1 for value in values if value < target) / len(values) * 100


class NationalTeamService:
    """国家队动向分析服务（只读）。"""

    def __init__(self, db: Session) -> None:
        """初始化。

        Args:
            db: 数据库会话。
        """
        self._indicators = MarketIndicatorRepository(db)
        self._holders = EtfHolderStructureRepository(db)
        self._bars = IndexDailyBarRepository(db)

    def holdings(
        self,
        *,
        start: date | None = None,
        end: date | None = None,
        bucket: str = TOTAL_BUCKET,
        threshold: float = DEFAULT_WAVE_THRESHOLD,
        disclosed_by: date | None = None,
    ) -> dict[str, Any]:
        """区间内的累计净申购、波段、机构持有量估算与分组明细。

        累计净申购以区间首日为 0 起点；机构持有量估算用全量序列和锚点计算后再截取
        区间，因此与区间起点无关。

        Args:
            start: 区间起点（含）；None 表示数据起点。
            end: 区间终点（含）；None 表示最新数据。
            bucket: 分组代码（``total`` 或 ``ETF_BUCKETS`` 之一）。
            threshold: 波段摆动阈值（亿元，正数）。
            disclosed_by: 给出时只用该日已过披露期限的锚点（日报按报告日取，避免用到
                当时尚未披露的定期报告）；None 表示使用全部已入库锚点（历史复盘视图）。

        Returns:
            ``{"bucket", "bucket_label", "buckets", "series", "anchors", "waves", "summary"}``；
            区间内无数据时 series 为空、summary 为 None。

        Raises:
            ValueError: 分组未知、阈值不为正或 start 晚于 end。
        """
        if bucket not in all_buckets():
            raise ValueError(f"未知的分组: {bucket}")
        if threshold <= 0:
            raise ValueError("波段阈值必须为正数")
        if start is not None and end is not None and start > end:
            raise ValueError("start 不能晚于 end")
        horizon = end or today_cn()
        flows_all = self._indicators.find_series(flow_code(bucket), _SERIES_EPOCH, horizon)
        mv_all = self._indicators.find_series(mv_code(bucket), _SERIES_EPOCH, horizon)
        base = {
            "bucket": bucket,
            "bucket_label": bucket_label(bucket),
            "buckets": [{"key": key, "label": bucket_label(key)} for key in all_buckets()],
        }
        mv_by_day = dict(mv_all)
        flows_all = [(day, value) for day, value in flows_all if day in mv_by_day]
        mv_all = [(day, mv_by_day[day]) for day, _value in flows_all]
        anchors = self._anchors(bucket, [day for day, _value in mv_all], disclosed_by)
        estimates = dict(
            estimate_institutional(
                mv_all, flows_all, [(mapped, value) for _period, mapped, value in anchors]
            )
        )
        window = [(day, value) for day, value in flows_all if start is None or day >= start]
        if not window:
            return {**base, "series": [], "anchors": [], "waves": [], "summary": None}
        window_start, window_end = window[0][0], window[-1][0]
        cum = cumulative(window)
        benchmark: dict[date, float] = {
            cast(date, bar.trade_date): float(bar.close_price)
            for bar in self._bars.find_by_code_date_range(_BENCHMARK_CODE, window_start, window_end)
            if bar.close_price
        }
        bucket_flows = (
            self._bucket_flows(window_start, window_end) if bucket == TOTAL_BUCKET else {}
        )
        series = [
            {
                "trade_date": day,
                "flow": flow,
                "cumulative": total,
                "mv": mv_by_day[day],
                "est_inst": estimates.get(day),
                "benchmark_close": benchmark.get(day),
                "bucket_flows": bucket_flows.get(day, {}),
            }
            for (day, flow), (_same, total) in zip(window, cum, strict=True)
        ]
        waves = [
            {
                "start_date": wave.start_date,
                "end_date": wave.end_date,
                "start_value": wave.start_value,
                "end_value": wave.end_value,
                "change": wave.change,
                "benchmark_start": benchmark.get(wave.start_date),
                "benchmark_end": benchmark.get(wave.end_date),
                "bucket_changes": self._sum_bucket_flows(
                    bucket_flows, wave.start_date, wave.end_date
                ),
            }
            for wave in zigzag_waves(cum, threshold)
        ]
        anchor_items = [
            {
                "period_end": period_end,
                "trade_date": mapped,
                "inst_mv": value,
                "mv": mv_by_day[mapped],
                "inst_ratio": value / mv_by_day[mapped] if mv_by_day[mapped] > 0 else None,
            }
            for period_end, mapped, value in anchors
            if window_start <= mapped <= window_end
        ]
        return {
            **base,
            "series": series,
            "anchors": anchor_items,
            "waves": waves,
            "summary": self._summary(flows_all, window, cum, estimates, anchors, mv_by_day),
        }

    def daily_snapshot(
        self, report_date: date, previous_trade_date: date | None = None
    ) -> dict[str, Any] | None:
        """日报用的宽基 ETF 资金摘要（截至报告日或上一交易日）。

        Tushare 份额在次一交易日才发布，报告日盘后生成日报时最新观测通常是上一交易日，
        因此接受截至上一交易日的观测，并用 ``trade_date`` 标明实际截至日。

        Args:
            report_date: 报告交易日。
            previous_trade_date: 报告日的上一交易日；给出时最新观测不早于它即可，
                None 时只接受报告日当天的观测。

        Returns:
            截至日 ``trade_date``、合计与各分组的 1 / 5 / 20 日净申购、合计单日净申购的
            历史百分位、机构持有量估算与距巅峰；最新 ``etf_flow_total`` 观测早于可接受的
            截至日时为 None。
        """
        flows_total = self._indicators.find_series(
            flow_code(TOTAL_BUCKET), _SERIES_EPOCH, report_date
        )
        earliest = previous_trade_date or report_date
        if not flows_total or flows_total[-1][0] < earliest:
            return None
        as_of = flows_total[-1][0]
        # 披露锚点按报告日判定可见性：报告日已过披露期限的定期报告都可以使用
        holdings = self.holdings(end=as_of, disclosed_by=report_date)
        summary = holdings["summary"] or {}
        items = []
        for key in all_buckets():
            series = (
                flows_total
                if key == TOTAL_BUCKET
                else self._indicators.find_series(flow_code(key), _SERIES_EPOCH, as_of)
            )
            if not series or series[-1][0] != as_of:
                continue
            items.append(
                {
                    "key": key,
                    "label": bucket_label(key),
                    "flow_1d": round(series[-1][1], 2),
                    "flow_5d": _round(_window_sum(series, 5)),
                    "flow_20d": _round(_window_sum(series, 20)),
                }
            )
        return {
            "trade_date": as_of.isoformat(),
            "basis": "宽基 ETF 份额变化 × 收盘价（篮子见数据管理「宽基 ETF 持有人结构」分区）",
            "items": items,
            "total_1d_percentile": round(
                _percentile_rank([value for _day, value in flows_total], flows_total[-1][1]), 1
            ),
            "est_inst": _round(summary.get("est_inst_latest")),
            "est_inst_peak": _round(summary.get("est_inst_peak")),
            "est_inst_peak_date": _iso(summary.get("est_inst_peak_date")),
            "latest_anchor_period": _iso(summary.get("latest_anchor_period")),
        }

    def _anchors(
        self, bucket: str, trade_days: list[date], disclosed_by: date | None
    ) -> list[tuple[date, date, float]]:
        """分组的半年度锚点，报告期末映射到份额市值序列里的交易日。

        Args:
            bucket: 分组代码。
            trade_days: 份额市值序列的交易日。
            disclosed_by: 给出时只保留该日已过披露期限的报告期。

        Returns:
            (报告期末, 映射交易日, 机构持有市值)。
        """
        if not trade_days:
            return []
        values = anchor_values(self._holders.find_all(list(BROAD_ETFS))).get(bucket, [])
        if disclosed_by is not None:
            due = latest_due_period(disclosed_by)
            values = [(period, value) for period, value in values if period <= due]
        return map_anchor_days(values, trade_days)

    def _bucket_flows(self, start: date, end: date) -> dict[date, dict[str, float]]:
        """区间内各分组逐日净申购。"""
        out: dict[date, dict[str, float]] = {}
        for key in ETF_BUCKETS:
            for day, value in self._indicators.find_series(flow_code(key), start, end):
                out.setdefault(day, {})[key] = value
        return out

    @staticmethod
    def _sum_bucket_flows(
        bucket_flows: dict[date, dict[str, float]], start: date, end: date
    ) -> dict[str, float]:
        """波段 (start, end] 内各分组净申购之和（起点当日不计入）。"""
        totals: dict[str, float] = {}
        for day, by_bucket in bucket_flows.items():
            if start < day <= end:
                for key, value in by_bucket.items():
                    totals[key] = totals.get(key, 0.0) + value
        return totals

    @staticmethod
    def _summary(
        flows_all: list[tuple[date, float]],
        window: list[tuple[date, float]],
        cum: list[tuple[date, float]],
        estimates: dict[date, float | None],
        anchors: list[tuple[date, date, float]],
        mv_by_day: dict[date, float],
    ) -> dict[str, Any]:
        """区间摘要：最新读数、累计巅峰与距巅峰、机构持有量估算巅峰与最新锚点。"""
        peak_day, peak_value = max(cum, key=lambda item: item[1])
        latest_day, latest_cum = cum[-1]
        window_days = {day for day, _value in window}
        est_window = [
            (day, value)
            for day, value in estimates.items()
            if day in window_days and value is not None
        ]
        est_peak = max(est_window, key=lambda item: item[1]) if est_window else None
        upto = [(day, value) for day, value in flows_all if day <= latest_day]
        latest_anchor = anchors[-1] if anchors else None
        return {
            "latest_date": latest_day,
            "flow_1d": window[-1][1],
            "flow_5d": _window_sum(upto, 5),
            "flow_20d": _window_sum(upto, 20),
            "cumulative": latest_cum,
            "cumulative_peak": peak_value,
            "cumulative_peak_date": peak_day,
            "from_peak": latest_cum - peak_value,
            "mv_latest": mv_by_day.get(latest_day),
            "est_inst_latest": estimates.get(latest_day),
            "est_inst_peak": est_peak[1] if est_peak else None,
            "est_inst_peak_date": est_peak[0] if est_peak else None,
            "latest_anchor_period": latest_anchor[0] if latest_anchor else None,
            "latest_anchor_inst_mv": latest_anchor[2] if latest_anchor else None,
        }


def _round(value: float | None) -> float | None:
    """保留两位小数，None 原样返回。"""
    return None if value is None else round(value, 2)


def _iso(value: date | None) -> str | None:
    """日期 → YYYY-MM-DD，None 原样返回。"""
    return None if value is None else value.isoformat()
