"""宏观看板只读服务：一次读取多条宏观 / 日频市场指标序列。

只读数据库，不触发上游拉取；未同步的指标返回空序列。宏观指标附带按发布滞后计算的
可见日（``factors/macro_period.macro_available_date``），与因子层的时点口径一致。
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from sqlalchemy.orm import Session

from quant_etf_api.domain.market_data.indicators import MACRO_INDICATORS, MARKET_INDICATORS
from quant_etf_api.factors.macro_period import macro_available_date, parse_macro_period
from quant_etf_api.infra.db.repositories.macro_indicator import MacroIndicatorRepository
from quant_etf_api.infra.db.repositories.market_indicator import MarketIndicatorRepository
from quant_etf_api.infra.time import today_cn
from quant_etf_api.schemas.market_data import MacroDashboardPoint, MacroDashboardSeries

#: 单次请求的指标数上限
MAX_DASHBOARD_CODES = 60


class UnknownIndicatorError(ValueError):
    """请求了未登记的指标代码。"""


class MacroDashboardService:
    """宏观看板序列读取。"""

    def __init__(self, db: Session) -> None:
        """初始化。

        Args:
            db: 数据库会话。
        """
        self._db = db

    def series(self, codes: Sequence[str], start: date) -> list[MacroDashboardSeries]:
        """读取多条指标自 start 起的序列（按请求顺序返回）。

        Args:
            codes: 指标代码（宏观或日频市场指标，去重后保持顺序）。
            start: 起始日；宏观指标按参考期过滤。

        Returns:
            序列列表；未同步的指标 points 为空。

        Raises:
            UnknownIndicatorError: 含未登记的代码或代码数超过上限。
        """
        ordered = list(dict.fromkeys(code.strip() for code in codes if code.strip()))
        unknown = [c for c in ordered if c not in MACRO_INDICATORS and c not in MARKET_INDICATORS]
        if unknown:
            raise UnknownIndicatorError(f"未知的指标代码: {', '.join(unknown)}")
        if len(ordered) > MAX_DASHBOARD_CODES:
            raise UnknownIndicatorError(f"单次最多请求 {MAX_DASHBOARD_CODES} 个指标")
        macro_codes = [c for c in ordered if c in MACRO_INDICATORS]
        macro_points = self._macro_points(macro_codes, start)
        market_repo = MarketIndicatorRepository(self._db)
        end = today_cn()
        result: list[MacroDashboardSeries] = []
        for code in ordered:
            if code in MACRO_INDICATORS:
                name, unit = MACRO_INDICATORS[code]
                points, source = macro_points.get(code, ([], None))
                result.append(
                    MacroDashboardSeries(
                        code=code, kind="macro", name=name, unit=unit, source=source, points=points
                    )
                )
                continue
            name, unit, _group = MARKET_INDICATORS[code]
            result.append(
                MacroDashboardSeries(
                    code=code,
                    kind="market",
                    name=name,
                    unit=unit,
                    points=[
                        MacroDashboardPoint(ref_date=day, available_date=day, value=value)
                        for day, value in market_repo.find_series(code, start, end)
                    ],
                )
            )
        return result

    def _macro_points(
        self, codes: list[str], start: date
    ) -> dict[str, tuple[list[MacroDashboardPoint], str | None]]:
        """读取宏观指标观测（按参考期升序）与最新一期的来源。"""
        if not codes:
            return {}
        grouped: dict[str, list[tuple[date, date, float, str | None]]] = {}
        for row in MacroIndicatorRepository(self._db).find_by_codes(codes):
            key = str(row.period_date or row.period)
            ref_date = parse_macro_period(key)
            available = macro_available_date(row.indicator_code, key)
            if ref_date is None or available is None or ref_date < start:
                continue
            grouped.setdefault(row.indicator_code, []).append(
                (ref_date, available, float(row.value), row.source)
            )
        result: dict[str, tuple[list[MacroDashboardPoint], str | None]] = {}
        for code, rows in grouped.items():
            rows.sort(key=lambda item: item[0])
            points = [
                MacroDashboardPoint(ref_date=ref, available_date=avail, value=value)
                for ref, avail, value, _source in rows
            ]
            result[code] = (points, rows[-1][3])
        return result
