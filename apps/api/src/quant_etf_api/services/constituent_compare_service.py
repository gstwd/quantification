"""指数成分对比与行业构成只读服务。

左侧固定为系统指数（benchmark_index），右侧可选申万一级行业或另一个系统指数：
- 指数成分：取不晚于 as_of 的最新成分事件起点（与指数复合因子面板同一口径），
  按股票去重；全部有权重时按指数权重，否则等权；as_of 早于首个事件时视为无数据，
  不用之后的快照回填。
- 申万行业成分：每只股票取不晚于 as_of 的最新归属事件，剔除已退市股票；
  权重用 as_of 前 30 个自然日内最近一条流通市值，取不到的股票不参与加权。
全部为 GET 只读链路，不写库、不入队。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from sqlalchemy.orm import Session

from quant_etf_api.domain.industry.constants import SW_L1_NAMES, normalize_sw_code
from quant_etf_api.domain.market_data.constituent_overlap import (
    UNMAPPED_INDUSTRY,
    aggregate_industry_exposure,
    compare_constituents,
    normalize_weights,
)
from quant_etf_api.infra.db.repositories.benchmark_index import BenchmarkIndexRepository
from quant_etf_api.infra.db.repositories.index_member import IndexMemberEventRepository
from quant_etf_api.infra.db.repositories.industry import (
    IndustryMembershipEventRepository,
    IndustryUniverseRepository,
)
from quant_etf_api.infra.db.repositories.stock import StockUniverseRepository
from quant_etf_api.infra.db.repositories.stock_daily import StockDailyBasicRepository
from quant_etf_api.schemas.market_data import (
    ConstituentCompareResponse,
    ConstituentCompareRow,
    ConstituentOverlapStats,
    ConstituentSide,
    IndustryExposureItem,
    IndustryExposureResponse,
)
from quant_etf_api.services.index_factor_panel_service import _merge_members_by_stock

TargetType = Literal["industry", "index"]

_CIRC_MV_LOOKBACK_DAYS = 30
_INDEX_NO_DATA_MESSAGE = "该日期没有成分数据（成分快照只在快照日及之后生效）"
_INDUSTRY_NO_DATA_MESSAGE = "该日期没有申万行业归属数据"
_UNMAPPED_NAME = "未归类"


class ConstituentTargetNotFound(LookupError):
    """指数或申万行业不存在。"""


@dataclass
class _Members:
    """一侧成分：描述信息与归一化权重。"""

    side: ConstituentSide
    weights: dict[str, float] = field(default_factory=dict)


class ConstituentCompareService:
    """指数成分对比与行业构成。"""

    def __init__(self, db: Session) -> None:
        self._db = db
        self._membership_cache: dict[date, dict[str, str]] = {}
        self._delisted_cache: dict[date, set[str]] = {}
        self._industry_names: dict[str, str] | None = None

    def compare(
        self,
        index_code: str,
        target_type: TargetType,
        target_code: str,
        as_of: date,
    ) -> ConstituentCompareResponse:
        """对比指数与申万行业或另一指数的成分。

        Args:
            index_code: 左侧系统指数代码。
            target_type: 右侧类型，``industry`` 或 ``index``。
            target_code: 右侧代码。
            as_of: 对比日期。

        Returns:
            两侧描述、相似度指标与逐股明细。

        Raises:
            ConstituentTargetNotFound: 指数或行业不存在。
            ValueError: 右侧与左侧是同一个指数。
        """
        if target_type == "index" and target_code == index_code:
            raise ValueError("对比对象不能是当前指数本身")
        left = self._index_members(index_code, as_of)
        if target_type == "index":
            right = self._index_members(target_code, as_of)
        else:
            right = self._industry_members(target_code, as_of)

        stats: ConstituentOverlapStats | None = None
        if left.weights and right.weights:
            overlap = compare_constituents(left.weights, right.weights)
            stats = ConstituentOverlapStats(
                intersection_count=overlap.intersection_count,
                left_only_count=overlap.left_only_count,
                right_only_count=overlap.right_only_count,
                union_count=overlap.union_count,
                jaccard=overlap.jaccard,
                left_coverage=overlap.left_coverage,
                right_coverage=overlap.right_coverage,
                left_weight_in_common=overlap.left_weight_in_common,
                right_weight_in_common=overlap.right_weight_in_common,
                weighted_overlap=overlap.weighted_overlap,
            )
        return ConstituentCompareResponse(
            as_of=as_of,
            left=left.side,
            right=right.side,
            stats=stats,
            rows=self._build_rows(left.weights, right.weights, as_of),
        )

    def industry_exposure(self, index_code: str, as_of: date) -> IndustryExposureResponse:
        """指数成分按申万一级行业汇总的权重构成。

        Args:
            index_code: 系统指数代码。
            as_of: 统计日期。

        Returns:
            按权重降序的行业构成；未映射股票归入「未归类」。

        Raises:
            ConstituentTargetNotFound: 指数不存在。
        """
        members = self._index_members(index_code, as_of)
        if not members.weights:
            return IndustryExposureResponse(as_of=as_of, index=members.side, items=[])
        membership = self._membership(as_of)
        delisted = self._delisted(as_of)
        industry_sizes: dict[str, int] = {}
        for stock_code, industry in membership.items():
            if stock_code not in delisted:
                industry_sizes[industry] = industry_sizes.get(industry, 0) + 1
        names = self._names_of_industries()
        items: list[IndustryExposureItem] = []
        for row in aggregate_industry_exposure(members.weights, membership):
            if row.industry_code == UNMAPPED_INDUSTRY:
                items.append(
                    IndustryExposureItem(
                        industry_name=_UNMAPPED_NAME,
                        weight=row.weight,
                        member_count=row.member_count,
                    )
                )
                continue
            size = industry_sizes.get(row.industry_code)
            items.append(
                IndustryExposureItem(
                    industry_code=row.industry_code,
                    industry_name=names.get(row.industry_code, row.industry_code),
                    weight=row.weight,
                    member_count=row.member_count,
                    industry_member_count=size,
                    industry_coverage=row.member_count / size if size else None,
                )
            )
        return IndustryExposureResponse(as_of=as_of, index=members.side, items=items)

    def _index_members(self, index_code: str, as_of: date) -> _Members:
        """读取指数在 as_of 生效的成分并归一化权重。"""
        index = BenchmarkIndexRepository(self._db).find_by_code(index_code)
        if index is None:
            raise ConstituentTargetNotFound(f"指数 {index_code} 不存在")
        rows = IndexMemberEventRepository(self._db).find_panel_rows([index_code], as_of, as_of)
        # 区间首尾同为 as_of 时只会命中不晚于 as_of 的最后一个事件起点
        members = _merge_members_by_stock(
            [
                {
                    "stock_code": stock_code,
                    "weight": weight,
                    "start_date": start_date,
                    "snapshot_type": snapshot_type,
                }
                for _, stock_code, weight, start_date, snapshot_type in rows
            ]
        )
        if not members:
            return _Members(
                side=ConstituentSide(
                    kind="index",
                    code=index_code,
                    name=index.name_cn,
                    available=False,
                    message=_INDEX_NO_DATA_MESSAGE,
                )
            )
        weights, basis, _ = normalize_weights(
            {member["stock_code"]: member["weight"] for member in members},
            weighted_basis="index_weight",
        )
        return _Members(
            side=ConstituentSide(
                kind="index",
                code=index_code,
                name=index.name_cn,
                available=True,
                member_count=len(weights),
                weight_basis=basis,
                effective_date=max(member["start_date"] for member in members),
            ),
            weights=weights,
        )

    def _industry_members(self, industry_code: str, as_of: date) -> _Members:
        """读取申万一级行业在 as_of 的成分并按流通市值归一化权重。"""
        code = normalize_sw_code(industry_code)
        names = self._names_of_industries()
        if code not in names:
            raise ConstituentTargetNotFound(f"申万行业 {industry_code} 不存在")
        delisted = self._delisted(as_of)
        codes = [
            stock_code
            for stock_code, industry in self._membership(as_of).items()
            if industry == code and stock_code not in delisted
        ]
        if not codes:
            return _Members(
                side=ConstituentSide(
                    kind="industry",
                    code=code,
                    name=names[code],
                    available=False,
                    message=_INDUSTRY_NO_DATA_MESSAGE,
                )
            )
        circ_mv = StockDailyBasicRepository(self._db).latest_circ_mv(
            codes, as_of, lookback_days=_CIRC_MV_LOOKBACK_DAYS
        )
        weights, basis, unweighted = normalize_weights(
            {
                stock_code: circ_mv[stock_code][1] if stock_code in circ_mv else None
                for stock_code in codes
            },
            weighted_basis="circ_mv",
            allow_partial=True,
        )
        effective = max((value[0] for value in circ_mv.values()), default=None)
        return _Members(
            side=ConstituentSide(
                kind="industry",
                code=code,
                name=names[code],
                available=True,
                member_count=len(weights),
                weight_basis=basis,
                effective_date=effective if basis == "circ_mv" else None,
                unweighted_count=unweighted,
            ),
            weights=weights,
        )

    def _build_rows(
        self,
        left: dict[str, float],
        right: dict[str, float],
        as_of: date,
    ) -> list[ConstituentCompareRow]:
        """合并两侧成分为逐股明细（按两侧较大权重降序）。"""
        codes = set(left) | set(right)
        if not codes:
            return []
        stocks = {
            stock.stock_code: stock.name_cn
            for stock in StockUniverseRepository(self._db).find_all(codes=sorted(codes))
        }
        membership = self._membership(as_of)
        names = self._names_of_industries()
        rows: list[ConstituentCompareRow] = []
        for code in codes:
            in_left = code in left
            in_right = code in right
            industry = membership.get(code)
            rows.append(
                ConstituentCompareRow(
                    stock_code=code,
                    stock_name=stocks.get(code),
                    industry_code=industry,
                    industry_name=names.get(industry) if industry else None,
                    group="both"
                    if in_left and in_right
                    else ("left_only" if in_left else "right_only"),
                    left_weight=left.get(code),
                    right_weight=right.get(code),
                )
            )
        rows.sort(
            key=lambda row: (-max(row.left_weight or 0.0, row.right_weight or 0.0), row.stock_code)
        )
        return rows

    def _membership(self, as_of: date) -> dict[str, str]:
        """as_of 时全市场个股 → 申万一级行业（单次请求内缓存）。"""
        cached = self._membership_cache.get(as_of)
        if cached is None:
            raw = IndustryMembershipEventRepository(self._db).current_membership_map(as_of)
            cached = {stock: normalize_sw_code(industry) for stock, industry in raw.items()}
            self._membership_cache[as_of] = cached
        return cached

    def _delisted(self, as_of: date) -> set[str]:
        """as_of 时已退市的股票（单次请求内缓存）。"""
        cached = self._delisted_cache.get(as_of)
        if cached is None:
            cached = StockUniverseRepository(self._db).find_delisted_codes(as_of)
            self._delisted_cache[as_of] = cached
        return cached

    def _names_of_industries(self) -> dict[str, str]:
        """申万一级行业代码 → 中文名（库内名称优先，缺失时用内置名称）。"""
        if self._industry_names is None:
            names = dict(SW_L1_NAMES)
            for row in IndustryUniverseRepository(self._db).find_all():
                names[normalize_sw_code(row.industry_code)] = row.name_cn
            self._industry_names = names
        return self._industry_names
