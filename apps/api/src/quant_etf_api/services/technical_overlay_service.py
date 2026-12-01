"""指数 K 线技术结构叠加服务。

读取指数日线，调用 ``domain/technical`` 计算截至目标日的趋势线、水平区域、摆动点与形态事件，
与正式因子模板 trendline / price_level / pattern_event 共用同一判定口径。只读：不写库、不入队、
不触发外部拉取。
"""

from __future__ import annotations

import math
from dataclasses import asdict
from datetime import date, timedelta
from typing import Any

from sqlalchemy.orm import Session

from quant_etf_api.domain.technical.levels import LevelZone
from quant_etf_api.domain.technical.overlay import OverlayParams, TechnicalOverlay, build_overlay
from quant_etf_api.domain.technical.patterns import PATTERN_OUTPUTS, PatternEvent
from quant_etf_api.domain.technical.series import PriceSeries, window_start
from quant_etf_api.domain.technical.trendlines import TrendlineState
from quant_etf_api.factors.base import period_lookback_days
from quant_etf_api.infra.db.repositories.index_daily_bar import IndexDailyBarRepository
from quant_etf_api.schemas.market_data import (
    OverlayEvent,
    OverlayLine,
    OverlayPivot,
    OverlayZone,
)
from quant_etf_api.schemas.market_data import TechnicalOverlay as TechnicalOverlaySchema

EVENT_LABELS: dict[str, str] = {
    "pullback_hold": "趋势线回踩站稳",
    "breakout_retest_hold": "突破回踩站稳",
    "support_break_reclaim": "跌破收回",
    "double_top_confirmed": "双顶确认",
    "double_bottom_confirmed": "双底确认",
}

_NOTES = [
    "结构只使用截至所选日期收盘的数据；摆动点需右侧若干根 K 线确认后才出现。",
    "叠加用于研究观察与校准判定参数，不构成交易信号或投资建议。",
]


class TechnicalOverlayError(ValueError):
    """叠加参数非法（映射为 HTTP 422）。"""


class TechnicalOverlayNotFound(LookupError):
    """指数在截止日之前没有可用日线（映射为 HTTP 404）。"""


class TechnicalOverlayService:
    """指数 K 线技术结构叠加的只读编排。"""

    def __init__(self, db: Session) -> None:
        """初始化服务。

        Args:
            db: 数据库会话。
        """
        self._bar_repo = IndexDailyBarRepository(db)

    def overlay(
        self, index_code: str, end_date: date | None, params: OverlayParams
    ) -> TechnicalOverlaySchema:
        """计算截至 end_date 收盘的技术结构叠加。

        Args:
            index_code: 指数代码。
            end_date: 截止日；缺省取该指数最新日线日期。
            params: 叠加参数。

        Returns:
            叠加响应；窗口数据不足的部分为空。

        Raises:
            TechnicalOverlayError: 参数组合非法。
            TechnicalOverlayNotFound: 截止日之前没有可用日线。
        """
        try:
            # 构造各子参数以提前触发领域层参数校验
            params.trendline("up")
            params.levels()
            params.patterns()
        except ValueError as exc:
            raise TechnicalOverlayError(str(exc)) from exc
        end = end_date or self._bar_repo.get_latest_date(index_code)
        if end is None:
            raise TechnicalOverlayNotFound(f"指数 {index_code} 没有日线数据")
        start = end - timedelta(days=period_lookback_days(params.required_bars) + 30)
        rows = self._bar_repo.find_by_code_date_range(index_code, start, end)
        dates, series = _clean(rows)
        if series is None:
            raise TechnicalOverlayNotFound(f"指数 {index_code} 在 {end} 之前没有完整高低收日线")
        t = len(dates) - 1
        result = build_overlay(series, t, params)
        return _to_schema(index_code, dates, series, result, params)


def _clean(rows: list[Any]) -> tuple[list[date], PriceSeries | None]:
    """按因子层同一口径清洗日线：高低收必须为正有限数且最高价不低于最低价。

    Args:
        rows: 升序日线 ORM 行。

    Returns:
        (日期列表, 价格序列)；没有合法行时序列为 None。
    """
    dates: list[date] = []
    highs: list[float] = []
    lows: list[float] = []
    closes: list[float] = []
    for row in rows:
        values = []
        for name in ("high_price", "low_price", "close_price"):
            raw = getattr(row, name, None)
            try:
                number = float(raw) if raw is not None else math.nan
            except (TypeError, ValueError):
                number = math.nan
            values.append(number)
        high, low, close = values
        if not all(math.isfinite(v) and v > 0 for v in values) or high < low:
            continue
        dates.append(row.trade_date)
        highs.append(high)
        lows.append(low)
        closes.append(close)
    if not dates:
        return dates, None
    return dates, PriceSeries(highs, lows, closes)


def _line(
    dates: list[date], line: TrendlineState | None, outputs: dict[str, float] | None
) -> OverlayLine | None:
    """把趋势线状态转为响应结构。"""
    if line is None or outputs is None:
        return None
    return OverlayLine(
        direction=line.direction,
        start_date=dates[line.anchor_a],
        start_value=round(line.value(line.anchor_a), 4),
        end_date=dates[line.t],
        end_value=round(line.value(line.t), 4),
        anchor_dates=[dates[line.anchor_a], dates[line.anchor_b]],
        touch_dates=[dates[i] for i in line.touches],
        break_date=dates[line.break_idx] if line.break_idx is not None else None,
        valid=line.valid,
        broken=line.broken,
        slope_pct_per_day=round(outputs["slope_pct_per_day"], 4),
        distance_pct=round(outputs["distance_pct"], 4),
        touch_count=int(outputs["touch_count"]),
        bars_since_touch=int(outputs["bars_since_touch"]),
    )


def _zone(
    dates: list[date], zone: LevelZone, support: LevelZone | None, resistance: LevelZone | None
) -> OverlayZone:
    """把水平区域转为响应结构。"""
    nearest = None
    if zone is support:
        nearest = "support"
    elif zone is resistance:
        nearest = "resistance"
    return OverlayZone(
        center=round(zone.center, 4),
        low=round(zone.low, 4),
        high=round(zone.high, 4),
        touches=zone.touches,
        origin="support" if zone.origin > 0 else "resistance",
        first_date=dates[zone.pivots[0]],
        last_touch_date=dates[zone.pivots[-1]],
        cross_date=dates[zone.last_cross_idx] if zone.last_cross_idx is not None else None,
        cross_dir=zone.cross_dir,
        nearest=nearest,
    )


def _event(dates: list[date], event: PatternEvent) -> OverlayEvent:
    """把形态事件转为响应结构。"""
    return OverlayEvent(
        kind=event.kind,
        label=EVENT_LABELS.get(event.kind, event.kind),
        formed_date=dates[event.formed_idx],
        confirm_date=dates[event.confirm_idx],
        level=round(event.level, 4),
        pivot_dates=[dates[i] for i in sorted(set(event.pivots))],
    )


def _to_schema(
    index_code: str,
    dates: list[date],
    series: PriceSeries,
    result: TechnicalOverlay,
    params: OverlayParams,
) -> TechnicalOverlaySchema:
    """组装叠加响应。"""
    levels = result.levels
    zones = (
        [_zone(dates, z, levels.support, levels.resistance) for z in levels.zones]
        if levels is not None
        else []
    )
    pivots = [
        OverlayPivot(trade_date=dates[i], price=round(series.highs[i], 4), kind="high")
        for i in result.pivot_highs
    ] + [
        OverlayPivot(trade_date=dates[i], price=round(series.lows[i], 4), kind="low")
        for i in result.pivot_lows
    ]
    pivots.sort(key=lambda p: p.trade_date)
    start = window_start(result.t, params.required_bars)
    level_outputs = {
        key: (round(value, 4) if value is not None else None)
        for key, value in (result.level_outputs or {}).items()
    }
    return TechnicalOverlaySchema(
        index_code=index_code,
        as_of=dates[result.t],
        close=round(series.closes[result.t], 4),
        window_start=dates[start] if start is not None else None,
        params=asdict(params),
        up_line=_line(dates, result.up, result.up_outputs),
        down_line=_line(dates, result.down, result.down_outputs),
        zones=zones,
        pivots=pivots,
        events=[_event(dates, e) for e in result.events.values() if e is not None],
        level_outputs=level_outputs,
        pattern_states={
            kind: 1 if result.events.get(kind) is not None else 0 for kind in PATTERN_OUTPUTS
        },
        notes=list(_NOTES),
    )
