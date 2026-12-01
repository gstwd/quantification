"""技术结构计算的价格序列容器、摆动点识别与区间极值查询。"""

from __future__ import annotations

import bisect
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field


def _build_sparse(values: list[float], pick: Callable[[float, float], float]) -> list[list[float]]:
    """构造区间极值稀疏表。

    Args:
        values: 原始序列。
        pick: 取极值函数（min 或 max）。

    Returns:
        稀疏表，第 k 层第 i 项为 values[i : i + 2**k] 的极值。
    """
    table = [list(values)]
    width = 1
    while width * 2 <= len(values):
        prev = table[-1]
        table.append([pick(prev[i], prev[i + width]) for i in range(len(values) - width * 2 + 1)])
        width *= 2
    return table


def _query_sparse(
    table: list[list[float]], start: int, end: int, pick: Callable[[float, float], float]
) -> float:
    """查询闭区间 [start, end] 的极值。

    Args:
        table: `_build_sparse` 构造的稀疏表。
        start: 起始下标（含）。
        end: 结束下标（含）。
        pick: 与构造时一致的取极值函数。

    Returns:
        区间极值。

    Raises:
        ValueError: 区间为空时抛出。
    """
    if start > end:
        raise ValueError("区间为空")
    level = (end - start + 1).bit_length() - 1
    return pick(table[level][start], table[level][end - (1 << level) + 1])


@dataclass
class PriceSeries:
    """已清洗的日线高低收序列。

    所有价格必须为正的有限数，三列等长并按日期升序。摆动点与区间极值按需计算并缓存，
    供同一序列上的多个目标日、多个参数组共享。

    Attributes:
        highs: 最高价序列。
        lows: 最低价序列。
        closes: 收盘价序列。
    """

    highs: list[float]
    lows: list[float]
    closes: list[float]
    log_highs: list[float] = field(init=False, repr=False)
    log_lows: list[float] = field(init=False, repr=False)
    log_closes: list[float] = field(init=False, repr=False)
    _pivots: dict[int, tuple[list[int], list[int]]] = field(
        default_factory=dict, init=False, repr=False
    )
    _sparse: dict[str, list[list[float]]] = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self) -> None:
        """校验序列并预先取对数。

        Raises:
            ValueError: 三列不等长或存在非正、非有限价格。
        """
        if not (len(self.highs) == len(self.lows) == len(self.closes)):
            raise ValueError("最高价、最低价、收盘价序列长度必须一致")
        for column in (self.highs, self.lows, self.closes):
            for value in column:
                if not math.isfinite(value) or value <= 0:
                    raise ValueError("价格序列必须为正的有限数")
        self.log_highs = [math.log(v) for v in self.highs]
        self.log_lows = [math.log(v) for v in self.lows]
        self.log_closes = [math.log(v) for v in self.closes]

    def __len__(self) -> int:
        """返回序列长度。"""
        return len(self.closes)

    def pivots(self, span: int) -> tuple[list[int], list[int]]:
        """识别全序列摆动高点与摆动低点下标（升序，结果缓存）。

        下标 i 为摆动高点：i 左侧 span 根的最高价都不高于 highs[i]，右侧 span 根都严格低于
        highs[i]（并列平台取最右一根，即价格离开平台的前一根）；摆动低点对称。判定只依赖 [i-span, i+span]，因此全序列算一次
        再按目标日过滤，与在截断序列上重算逐位一致。

        Args:
            span: 左右跨度，必须不小于 1。

        Returns:
            (摆动高点下标, 摆动低点下标)。

        Raises:
            ValueError: span 小于 1。
        """
        if span < 1:
            raise ValueError("摆动跨度必须不小于 1")
        cached = self._pivots.get(span)
        if cached is not None:
            return cached
        highs_idx: list[int] = []
        lows_idx: list[int] = []
        n = len(self.closes)
        for i in range(span, n - span):
            h = self.highs[i]
            if all(self.highs[j] <= h for j in range(i - span, i)) and all(
                self.highs[j] < h for j in range(i + 1, i + span + 1)
            ):
                highs_idx.append(i)
            low = self.lows[i]
            if all(self.lows[j] >= low for j in range(i - span, i)) and all(
                self.lows[j] > low for j in range(i + 1, i + span + 1)
            ):
                lows_idx.append(i)
        self._pivots[span] = (highs_idx, lows_idx)
        return highs_idx, lows_idx

    def range_min(self, column: str, start: int, end: int) -> float:
        """查询某列在闭区间 [start, end] 的最小值。

        Args:
            column: highs / lows / closes。
            start: 起始下标（含）。
            end: 结束下标（含）。

        Returns:
            区间最小值。
        """
        return _query_sparse(self._table(column, "min"), start, end, min)

    def range_max(self, column: str, start: int, end: int) -> float:
        """查询某列在闭区间 [start, end] 的最大值。

        Args:
            column: highs / lows / closes。
            start: 起始下标（含）。
            end: 结束下标（含）。

        Returns:
            区间最大值。
        """
        return _query_sparse(self._table(column, "max"), start, end, max)

    def _table(self, column: str, kind: str) -> list[list[float]]:
        """返回指定列与极值方向的稀疏表（结果缓存）。"""
        key = f"{column}:{kind}"
        table = self._sparse.get(key)
        if table is None:
            values: list[float] = getattr(self, column)
            table = _build_sparse(values, min if kind == "min" else max)
            self._sparse[key] = table
        return table


def window_start(t: int, window: int) -> int | None:
    """返回以 t 结尾、长度为 window 的尾部窗口起点；数据不足时返回 None。

    Args:
        t: 目标日下标。
        window: 窗口长度（交易日）。

    Returns:
        窗口起点下标，或 None。
    """
    start = t - window + 1
    return start if start >= 0 else None


def confirmed_pivots(pivots: Sequence[int], start: int, t: int, span: int) -> list[int]:
    """筛选窗口内、在 t 日收盘后已确认的摆动点。

    摆动点 i 需要右侧 span 根 K 线才能确认，因此只保留 i+span ≤ t；同时要求 i-span ≥ start，
    使判定所需的数据全部落在固定窗口内，保证实时与长历史上下文结果一致。

    Args:
        pivots: 全序列摆动点下标（升序）。
        start: 窗口起点下标。
        t: 目标日下标。
        span: 摆动跨度。

    Returns:
        已确认的摆动点下标（升序）。
    """
    lo = bisect.bisect_left(pivots, start + span)
    hi = bisect.bisect_right(pivots, t - span)
    return list(pivots[lo:hi])
