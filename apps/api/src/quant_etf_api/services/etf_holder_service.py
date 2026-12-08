"""宽基 ETF 持有人结构同步：东方财富 F10 持有人结构 + Tushare 期末收盘价 → etf_holder_structure。

只服务于国家队持仓量估算的半年度锚点。分区为篮子 ETF 代码；单只 ETF 失败只记错误，
不影响其他 ETF，也不覆盖已有数据。只保留 6 月 30 日 / 12 月 31 日报告期（跳过基金成立日
那一行）；增量同步只补尚未入库（或期末收盘价缺失）的报告期，重建时覆盖全部报告期。
"""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import date, timedelta
from typing import Any

from sqlalchemy.orm import Session

from quant_etf_api.domain.common.errors import describe_exception
from quant_etf_api.domain.market_data.etf_flow import (
    BROAD_ETFS,
    close_on_or_before,
    is_report_period_end,
)
from quant_etf_api.infra.clients.fund_holder_client import EastmoneyFundHolderClient
from quant_etf_api.infra.clients.market_indicator_client import TushareMarketIndicatorClient
from quant_etf_api.infra.db.repositories.etf_holder import EtfHolderStructureRepository

logger = logging.getLogger(__name__)

#: 最早保留的报告期（日频净申购从 2015 年起，锚点从其前一个报告期起）
HOLDER_EPOCH = date(2014, 12, 31)
# 取期末收盘价时向前多拉的自然日（报告期末可能落在长假）
_CLOSE_LOOKBACK_DAYS = 20


class EtfHolderService:
    """宽基 ETF 持有人结构同步服务。"""

    def __init__(
        self,
        db: Session,
        holder_client: EastmoneyFundHolderClient | None = None,
        tushare_client: TushareMarketIndicatorClient | None = None,
    ) -> None:
        """初始化。

        Args:
            db: 数据库会话。
            holder_client: 东方财富持有人结构客户端（测试可注入）。
            tushare_client: Tushare 客户端，用于期末收盘价（测试可注入）。
        """
        self._db = db
        self._repo = EtfHolderStructureRepository(db)
        self._holder = holder_client or EastmoneyFundHolderClient()
        self._tushare = tushare_client or TushareMarketIndicatorClient()

    def sync(
        self,
        end: date,
        *,
        partition_key: str | None = None,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        """同步一只或全部篮子 ETF 的持有人结构。

        Args:
            end: 截止日期（只保留不晚于它的报告期）。
            partition_key: ETF 代码；给出时只同步这一只。
            overwrite: True 时覆盖已有报告期（重建）；False 时只补缺失报告期。

        Returns:
            ``{"records", "errors", "sources", "ranges"}``。

        Raises:
            ValueError: ETF 代码不在篮子里。
        """
        if partition_key is not None and partition_key not in BROAD_ETFS:
            raise ValueError(f"未知的篮子 ETF: {partition_key}")
        codes = [partition_key] if partition_key is not None else list(BROAD_ETFS)
        existing = {} if overwrite else self._repo.periods_by_code(codes)
        records = 0
        errors: list[str] = []
        sources: dict[str, int] = {}
        ranges: list[dict[str, Any]] = []
        for code in codes:
            try:
                rows = [
                    row
                    for row in self._holder.fetch_holder_structure(code)
                    if HOLDER_EPOCH <= row.period_end <= end
                    and is_report_period_end(row.period_end)
                    and row.period_end not in existing.get(code, set())
                ]
                if not rows:
                    continue
                first = min(row.period_end for row in rows)
                last = max(row.period_end for row in rows)
                closes = self._tushare.fetch_etf_closes(
                    code, first - timedelta(days=_CLOSE_LOOKBACK_DAYS), last
                )
                rows = [
                    replace(row, period_close=close_on_or_before(row.period_end, closes))
                    for row in rows
                ]
                # 增量模式已排除带收盘价的已有报告期，冲突只会是收盘价缺失的旧行，直接覆盖补齐
                written = self._repo.upsert(rows, overwrite=True)
                self._db.commit()
            except Exception as exc:  # noqa: BLE001
                # 单只 ETF 失败不影响其他 ETF，也不覆盖已有数据
                self._db.rollback()
                logger.warning("ETF 持有人结构同步失败: code=%s", code, exc_info=True)
                errors.append(f"{code}: {describe_exception(exc)}")
                continue
            records += written
            sources["eastmoney"] = sources.get("eastmoney", 0) + written
            missing_close = [row.period_end for row in rows if row.period_close is None]
            if missing_close:
                errors.append(
                    f"{code}: {len(missing_close)} 个报告期未取到期末收盘价"
                    f"（首个 {missing_close[0]}），下次同步会重试"
                )
            ranges.append({"partition": code, "start": first.isoformat(), "end": last.isoformat()})
        return {"records": records, "errors": errors, "sources": sources, "ranges": ranges}
