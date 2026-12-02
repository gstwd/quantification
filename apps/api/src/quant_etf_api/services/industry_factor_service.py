"""行业因子面板构建服务（RRG / 扩散数量占比）。

扩散按行业分批加载成员股收盘，避免全市场收盘一次物化导致的 OOM。
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from quant_etf_api.domain.industry.constants import (
    SW_EXCLUDED_INDUSTRY_CODES,
    normalize_sw_code,
)
from quant_etf_api.domain.industry.diffusion_panel import (
    build_membership_chains,
    industry_diffusion_series,
    member_stock_codes,
)
from quant_etf_api.domain.industry.factor_algo import (
    classify_quadrant,
    compute_rrg,
    equal_weight_benchmark,
)
from quant_etf_api.infra.db.repositories.industry import (
    IndustryDailyBarRepository,
    IndustryMembershipEventRepository,
    IndustryUniverseRepository,
    StockDailyCloseRepository,
)

logger = logging.getLogger(__name__)

# RS-Momentum 默认 warm-up 318 个交易日，折算自然日安全缓冲约 520 天
_RRG_WARMUP_NATURAL_DAYS = 520

# 行业因子 ID → IndustryRotationInput 字段映射
_FACTOR_ID_TO_ROTATION_FIELD: dict[str, str] = {
    "rrg_rs_ratio": "rs_ratio",
    "rrg_rs_momentum": "rs_momentum",
    "rrg_quadrant": "quadrant",
    "diffusion_count_ratio": "diffusion",
}


def _diffusion_buffer_natural_days(lookback: int, smooth_window: int) -> int:
    """按扩散参数估算需要的自然日回看缓冲。

    扩散需要在输出起始日之前回看 lookback + smooth_window - 1 个交易日，
    A 股约 244 个交易日/年，按 1.5 系数（≈366 自然日/244 交易日）估算，
    另加 40 天安全垫。默认参数 220/20 得到约 400 天，与原固定缓冲一致。

    Args:
        lookback: 上涨判定回看交易日数。
        smooth_window: MA 平滑窗口。

    Returns:
        自然日缓冲天数。
    """
    return int((lookback + smooth_window) * 1.5) + 40


class IndustryFactorService:
    """构建行业因子宽表面板（RRG 与扩散），供研究和指数因子按需消费。"""

    def __init__(self, db: Session) -> None:
        """初始化行业因子服务。

        Args:
            db: SQLAlchemy 同步 Session。
        """
        self._db = db
        self._bar_repo = IndustryDailyBarRepository(db)
        self._universe_repo = IndustryUniverseRepository(db)
        self._membership_repo = IndustryMembershipEventRepository(db)
        self._close_repo = StockDailyCloseRepository(db)

    def resolve_industry_codes(self, codes: list[str] | None = None) -> list[str]:
        """解析行业代码列表，为空时返回全部启用行业（升序）。"""
        if codes:
            return sorted({normalize_sw_code(code) for code in codes})
        return self._universe_repo.find_active_codes()

    def build_panels(
        self,
        *,
        start: date,
        end: date,
        industry_codes: list[str] | None = None,
        lookback_ratio: int = 220,
        lookback_mom: int = 60,
        smooth_window: int = 20,
        diffusion_lookback: int = 220,
        benchmark_exclude: list[str] | None = None,
        need_rrg: bool = True,
        need_diffusion: bool = True,
    ) -> dict[str, Any]:
        """构建行业因子面板。

        自动向前多取 warm-up 行情/成分数据，返回的面板仅含 [start, end] 行。

        Returns:
            dict：rs_ratio/rs_momentum/quadrant/diffusion 为 DataFrame，
            industry_close 为行业收盘价宽表，trading_dates 为交易日列表。
        """
        codes = self.resolve_industry_codes(industry_codes)
        excluded = {
            normalize_sw_code(code)
            for code in (benchmark_exclude or list(SW_EXCLUDED_INDUSTRY_CODES))
        }
        bar_start = start - timedelta(days=_RRG_WARMUP_NATURAL_DAYS)
        bars = self._bar_repo.find_range(bar_start, end, codes)
        if not bars:
            raise ValueError("行业日线无数据，请先执行 industry backfill-bars")
        close = _bars_to_close_panel(bars, codes)
        market_dates = [d.date() for d in close.index]
        trading_dates = [d for d in market_dates if start <= d <= end]

        rs_ratio = pd.DataFrame(index=close.index, columns=close.columns, dtype=float)
        rs_momentum = pd.DataFrame(index=close.index, columns=close.columns, dtype=float)
        quadrant = pd.DataFrame(index=close.index, columns=close.columns, dtype=float)
        if need_rrg:
            benchmark_close = close.drop(columns=list(excluded & set(close.columns)))
            benchmark = equal_weight_benchmark(benchmark_close)
            try:
                ratio_panel, momentum_panel = compute_rrg(
                    close,
                    benchmark,
                    lookback_ratio=lookback_ratio,
                    lookback_mom=lookback_mom,
                    smooth_window=smooth_window,
                )
                rs_ratio = ratio_panel
                rs_momentum = momentum_panel
                quadrant = classify_quadrant(ratio_panel, momentum_panel)
            except ValueError as e:
                logger.warning("RRG warm-up 数据不足: %s", e)
                rs_ratio = rs_ratio.iloc[:0]
                rs_momentum = rs_momentum.iloc[:0]
                quadrant = quadrant.iloc[:0]

        diffusion = pd.DataFrame(index=close.index, columns=close.columns, dtype=float)
        if need_diffusion:
            try:
                diffusion = self._build_diffusion_panel(
                    start=start,
                    end=end,
                    codes=codes,
                    lookback=diffusion_lookback,
                    smooth_window=smooth_window,
                    market_dates=market_dates,
                )
            except ValueError as e:
                logger.warning("扩散指标计算失败: %s", e)
                diffusion = diffusion.iloc[:0]

        def _slice(panel: pd.DataFrame) -> pd.DataFrame:
            if panel.empty:
                return panel
            return panel.loc[
                (panel.index >= pd.Timestamp(start))
                & (panel.index <= pd.Timestamp(end))
            ]

        return {
            "rs_ratio": _slice(rs_ratio),
            "rs_momentum": _slice(rs_momentum),
            "quadrant": _slice(quadrant),
            "diffusion": _slice(diffusion),
            "industry_close": _slice(close),
            "trading_dates": trading_dates,
            "market_dates": market_dates,
            "industry_codes": codes,
        }

    def _build_diffusion_panel(
        self,
        *,
        start: date,
        end: date,
        codes: list[str],
        lookback: int,
        smooth_window: int,
        market_dates: list[date],
    ) -> pd.DataFrame:
        """按行业分批构建扩散面板（内存有界）。

        Returns:
            date × industry_code 扩散宽表。

        Raises:
            ValueError: 无可用交易日、无成分事件或所选行业均无成员股。
        """
        if not market_dates:
            raise ValueError("行业日线无可用交易日，无法构建扩散面板")
        buffer_days = _diffusion_buffer_natural_days(lookback, smooth_window)
        index_start = start - timedelta(days=buffer_days)
        index_dates = [d for d in market_dates if index_start <= d <= end]
        if not index_dates:
            raise ValueError("扩散窗口内无市场交易日，请检查行业日线覆盖")
        events = self._membership_repo.find_events_until(end)
        if not events:
            raise ValueError("行业成分无数据，请先执行 industry backfill-membership")
        chains = build_membership_chains(events)

        series_map: dict[str, pd.Series] = {}
        for code in codes:
            members = member_stock_codes(chains, code)
            if not members:
                continue
            rows = self._close_repo.find_close_rows(index_dates[0], end, members)
            series, _ = industry_diffusion_series(
                rows,
                index_dates,
                chains,
                code,
                lookback=lookback,
                smooth_window=smooth_window,
                members=members,
            )
            series_map[code] = series

        if not series_map:
            raise ValueError("所选行业均无成分事件，扩散面板为空")
        frame = pd.DataFrame(series_map, index=pd.DatetimeIndex(index_dates))
        return frame.reindex(columns=codes)


def _bars_to_close_panel(rows: list[Any], codes: list[str]) -> pd.DataFrame:
    """将行业日线 ORM 行转成 date × industry_code 收盘价宽表。"""
    data: dict[date, dict[str, float]] = {}
    for row in rows:
        if row.close_price is None:
            continue
        data.setdefault(row.trade_date, {})[row.industry_code] = float(row.close_price)
    frame = pd.DataFrame.from_dict(data, orient="index")
    frame.index = pd.DatetimeIndex(frame.index)
    frame = frame.sort_index()
    return frame.reindex(columns=[c for c in codes if c in frame.columns])


def _stock_close_panel(rows: list[Any]) -> pd.DataFrame:
    """将个股收盘 ORM 行转成 date × stock_code 收盘价宽表。"""
    data: dict[date, dict[str, float]] = {}
    for row in rows:
        if row.close is None:
            continue
        data.setdefault(row.trade_date, {})[row.stock_code] = float(row.close)
    frame = pd.DataFrame.from_dict(data, orient="index")
    frame.index = pd.DatetimeIndex(frame.index)
    return frame.sort_index()


def _membership_panel(
    events: list[Any],
    dates: pd.DatetimeIndex,
    stock_columns: pd.Index,
) -> tuple[pd.DataFrame, list[str]]:
    """把成分事件流扩展为 date × stock 的行业序号宽表（数值标签）。

    对每只股票取 start_date <= 当日的最新事件作为当日归属；无归属记 NaN。
    """
    stocks = sorted(stock_columns.astype(str).tolist())
    stock_index = {code: i for i, code in enumerate(stocks)}
    industry_codes = sorted({event.industry_code for event in events})
    code_index = {code: i for i, code in enumerate(industry_codes)}
    event_rows = sorted(events, key=lambda e: e.start_date)
    cur = np.full(len(stocks), np.nan, dtype=np.float32)
    pointer = 0
    matrix_rows: list[np.ndarray] = []
    for d in dates:
        while pointer < len(event_rows) and event_rows[pointer].start_date <= d.date():
            event = event_rows[pointer]
            si = stock_index.get(event.stock_code)
            if si is not None:
                cur[si] = float(code_index[event.industry_code])
            pointer += 1
        matrix_rows.append(cur.copy())
    if not matrix_rows:
        return pd.DataFrame(index=dates, columns=stocks, dtype=float), industry_codes
    matrix = np.vstack(matrix_rows)
    return pd.DataFrame(matrix, index=dates, columns=stocks), industry_codes
