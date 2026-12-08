"""宽基 ETF 持有人结构仓库：etf_holder_structure 的幂等写入与读取。"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import date

from sqlalchemy.dialects.postgresql import insert as pg_insert

from quant_etf_api.domain.market_data.etf_flow import EtfHolderStructure
from quant_etf_api.infra.db.models.core import EtfHolderStructureModel
from quant_etf_api.infra.db.repositories.base import BaseRepository
from quant_etf_api.infra.time import utcnow_aware


class EtfHolderStructureRepository(BaseRepository):
    """etf_holder_structure 表仓库（事务由调用方管理）。"""

    def upsert(self, rows: Iterable[EtfHolderStructure], *, overwrite: bool) -> int:
        """幂等写入。

        Args:
            rows: 持有人结构行。
            overwrite: True 时覆盖已有 (ETF, 报告期)；False 时跳过已存在的行。

        Returns:
            提交写入的行数。
        """
        payload = [
            {
                "ts_code": row.ts_code,
                "period_end": row.period_end,
                "inst_ratio": row.inst_ratio,
                "total_share": row.total_share,
                "period_close": row.period_close,
                "source": row.source,
                "ingested_at": utcnow_aware(),
            }
            for row in rows
        ]
        if not payload:
            return 0
        statement = pg_insert(EtfHolderStructureModel).values(payload)
        if overwrite:
            statement = statement.on_conflict_do_update(
                constraint="uq_etf_holder_structure",
                set_={
                    "inst_ratio": statement.excluded.inst_ratio,
                    "total_share": statement.excluded.total_share,
                    "period_close": statement.excluded.period_close,
                    "source": statement.excluded.source,
                    "ingested_at": statement.excluded.ingested_at,
                },
            )
        else:
            statement = statement.on_conflict_do_nothing(constraint="uq_etf_holder_structure")
        self._db.execute(statement)
        return len(payload)

    def periods_by_code(self, codes: Sequence[str]) -> dict[str, set[date]]:
        """各 ETF 已入库的报告期（期末收盘价缺失的报告期不算，下次同步会重拉）。

        Args:
            codes: ETF 代码。

        Returns:
            {代码: 报告期集合}。
        """
        rows = (
            self._db.query(EtfHolderStructureModel.ts_code, EtfHolderStructureModel.period_end)
            .filter(
                EtfHolderStructureModel.ts_code.in_(list(codes)),
                EtfHolderStructureModel.period_close.is_not(None),
            )
            .all()
        )
        out: dict[str, set[date]] = {}
        for code, period_end in rows:
            out.setdefault(code, set()).add(period_end)
        return out

    def find_all(self, codes: Sequence[str]) -> list[EtfHolderStructure]:
        """读取指定 ETF 的全部持有人结构。

        Args:
            codes: ETF 代码。

        Returns:
            按 (报告期, 代码) 升序的持有人结构。
        """
        rows = (
            self._db.query(EtfHolderStructureModel)
            .filter(EtfHolderStructureModel.ts_code.in_(list(codes)))
            .order_by(EtfHolderStructureModel.period_end, EtfHolderStructureModel.ts_code)
            .all()
        )
        return [
            EtfHolderStructure(
                ts_code=row.ts_code,
                period_end=row.period_end,
                inst_ratio=float(row.inst_ratio),
                total_share=float(row.total_share),
                period_close=None if row.period_close is None else float(row.period_close),
                source=row.source,
            )
            for row in rows
        ]
