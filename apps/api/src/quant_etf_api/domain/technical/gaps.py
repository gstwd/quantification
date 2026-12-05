"""跳空缺口：严格缺口识别、回补判定与目标日状态分量。

口径：

- 严格缺口：第 i 根最低价高于第 i-1 根最高价为向上缺口，最高价低于前一根最低价为向下缺口；
  缺口幅度（相对前一根最高 / 最低价）须超过 ``min_gap_pct``。缺口区间为两根 K 线之间的真空带。
- 回补：向上缺口之后首个最低价不高于缺口前一根最高价的交易日记为回补日（向下缺口镜像），
  即价格完整回到缺口起点；部分回补只收窄剩余缺口区间，不算回补。
- 方向符号：除岛形反转外，分量的符号都表示缺口方向（+ 向上缺口，− 向下缺口）；岛形反转的
  符号表示反转后的方向（−1 顶部岛形，+1 底部岛形）。

为使实时短上下文与回测长上下文结果一致，目标日 t 只考虑以 t 结尾的固定窗口内形成的缺口
（缺口前一根也须在窗口内），回补只看 t 及之前的数据。
"""

from __future__ import annotations

from dataclasses import dataclass

from quant_etf_api.domain.technical.series import PriceSeries, window_start

GAP_OUTPUTS = (
    "gap_pct",
    "overnight_pct",
    "breakaway",
    "unfilled_run",
    "support_gap_distance_pct",
    "resistance_gap_distance_pct",
    "quick_fill",
    "island_reversal",
)


@dataclass(frozen=True)
class GapParams:
    """缺口状态参数。

    Attributes:
        window: 固定尾部窗口（交易日），只统计窗口内形成的缺口。
        min_gap_pct: 缺口幅度下限（%），不超过该幅度的跳空不计。
        breakout_window: 突破缺口判定的前高 / 前低回望（交易日）。
        fill_window: 快速回补判定：缺口形成后多少个交易日内回补（含）。
        event_window: 事件类分量（突破缺口、快速回补、岛形反转）确认后保持的交易日数。
        island_max_bars: 岛形反转中被孤立 K 线的最多根数。
    """

    window: int = 120
    min_gap_pct: float = 0.0
    breakout_window: int = 20
    fill_window: int = 5
    event_window: int = 5
    island_max_bars: int = 10

    def __post_init__(self) -> None:
        """校验参数。

        Raises:
            ValueError: 参数越界，或突破回望不短于窗口。
        """
        if self.window < 2 or self.min_gap_pct < 0:
            raise ValueError("缺口窗口不得小于 2，幅度下限不得为负")
        if min(self.breakout_window, self.fill_window, self.event_window) < 1:
            raise ValueError("缺口回望、回补与事件窗口必须为正")
        if self.island_max_bars < 1:
            raise ValueError("岛形 K 线根数必须为正")
        if self.breakout_window >= self.window:
            raise ValueError("突破缺口回望必须短于窗口")


@dataclass(frozen=True)
class Gap:
    """一个严格缺口。

    Attributes:
        index: 缺口形成日下标（缺口在 index-1 与 index 之间）。
        direction: +1 向上缺口，-1 向下缺口。
        size_pct: 缺口幅度（%），向下缺口为负。
        edge: 缺口起点价格：向上缺口为前一根最高价，向下缺口为前一根最低价。
        fill_index: 回补日下标；全序列内未回补时为 None。
    """

    index: int
    direction: int
    size_pct: float
    edge: float
    fill_index: int | None

    def filled_by(self, t: int) -> bool:
        """返回缺口在 t 日（含）收盘时是否已回补。"""
        return self.fill_index is not None and self.fill_index <= t


def detect_gaps(series: PriceSeries, min_gap_pct: float) -> list[Gap]:
    """识别全序列的严格缺口及各自回补日。

    回补日只取决于缺口之后的价格，与目标日无关，因此全序列算一次再按目标日过滤。

    Args:
        series: 已清洗的高低收序列。
        min_gap_pct: 缺口幅度下限（%）。

    Returns:
        按形成日升序的缺口列表。
    """
    highs, lows = series.highs, series.lows
    threshold = 1.0 + min_gap_pct / 100.0
    gaps: list[Gap] = []
    for i in range(1, len(series)):
        if lows[i] > highs[i - 1] * threshold:
            edge = highs[i - 1]
            fill = next((j for j in range(i + 1, len(series)) if lows[j] <= edge), None)
            gaps.append(Gap(i, 1, (lows[i] / edge - 1.0) * 100.0, edge, fill))
        elif highs[i] * threshold < lows[i - 1]:
            edge = lows[i - 1]
            fill = next((j for j in range(i + 1, len(series)) if highs[j] >= edge), None)
            gaps.append(Gap(i, -1, (highs[i] / edge - 1.0) * 100.0, edge, fill))
    return gaps


def gap_outputs(
    series: PriceSeries,
    opens: list[float | None],
    gaps: list[Gap],
    t: int,
    params: GapParams,
) -> dict[str, float | None] | None:
    """计算目标日 t 的全部缺口分量。

    Args:
        series: 已清洗的高低收序列。
        opens: 与 series 等长的开盘价，缺失为 None。
        gaps: `detect_gaps` 在同一序列、同一幅度下限下的结果。
        t: 目标日下标。
        params: 缺口参数。

    Returns:
        分量取值：gap_pct（当日缺口幅度%，无缺口为 0）、overnight_pct（开盘相对前收盘%，
        开盘价缺失为 None）、breakaway（近 event_window 日内形成且未回补的突破缺口方向，
        无为 0）、unfilled_run（最近一串同向未回补缺口的带符号个数）、
        support_gap_distance_pct（收盘相对最近未回补向上缺口剩余区间上沿%，无为 None）、
        resistance_gap_distance_pct（最近未回补向下缺口剩余区间下沿相对收盘%，无为 None）、
        quick_fill（近 event_window 日内有缺口在形成后 fill_window 日内被回补时取该缺口方向，
        无为 0）、island_reversal（近 event_window 日内确认的岛形反转，顶部 −1、底部 +1，
        无为 0）；数据不足窗口时返回 None。
    """
    start = window_start(t, params.window)
    if start is None:
        return None
    closes = series.closes
    in_window = [g for g in gaps if start < g.index <= t]
    today = in_window[-1] if in_window and in_window[-1].index == t else None
    open_t = opens[t]
    return {
        "gap_pct": today.size_pct if today else 0.0,
        "overnight_pct": (
            (open_t / closes[t - 1] - 1.0) * 100.0 if open_t is not None and t >= 1 else None
        ),
        "breakaway": float(_breakaway(series, in_window, start, t, params)),
        "unfilled_run": float(_unfilled_run(in_window, t)),
        "support_gap_distance_pct": _support_distance(series, in_window, t),
        "resistance_gap_distance_pct": _resistance_distance(series, in_window, t),
        "quick_fill": float(_quick_fill(in_window, t, params)),
        "island_reversal": float(_island_reversal(series, in_window, t, params)),
    }


def _breakaway(series: PriceSeries, gaps: list[Gap], start: int, t: int, params: GapParams) -> int:
    """返回近 event_window 日内形成、仍未回补、收盘越过前 N 日极值的最近缺口方向。"""
    for gap in reversed(gaps):
        if t - gap.index >= params.event_window:
            break
        i = gap.index
        lo = i - params.breakout_window
        if gap.filled_by(t) or lo < start:
            continue
        if gap.direction > 0 and series.closes[i] > series.range_max("highs", lo, i - 1):
            return 1
        if gap.direction < 0 and series.closes[i] < series.range_min("lows", lo, i - 1):
            return -1
    return 0


def _unfilled_run(gaps: list[Gap], t: int) -> int:
    """从最近的缺口往前数连续同向且未回补的缺口个数，带方向符号。"""
    if not gaps:
        return 0
    direction = gaps[-1].direction
    count = 0
    for gap in reversed(gaps):
        if gap.direction != direction or gap.filled_by(t):
            break
        count += 1
    return direction * count


def _support_distance(series: PriceSeries, gaps: list[Gap], t: int) -> float | None:
    """收盘相对最近（剩余上沿最高）的未回补向上缺口剩余区间上沿的距离（%）。"""
    tops = [
        series.range_min("lows", g.index, t) for g in gaps if g.direction > 0 and not g.filled_by(t)
    ]
    if not tops:
        return None
    return (series.closes[t] / max(tops) - 1.0) * 100.0


def _resistance_distance(series: PriceSeries, gaps: list[Gap], t: int) -> float | None:
    """最近（剩余下沿最低）的未回补向下缺口剩余区间下沿相对收盘的距离（%）。"""
    bottoms = [
        series.range_max("highs", g.index, t)
        for g in gaps
        if g.direction < 0 and not g.filled_by(t)
    ]
    if not bottoms:
        return None
    return (min(bottoms) / series.closes[t] - 1.0) * 100.0


def _quick_fill(gaps: list[Gap], t: int, params: GapParams) -> int:
    """返回近 event_window 日内回补、且回补距形成不超过 fill_window 日的最近缺口方向。"""
    latest: Gap | None = None
    for gap in gaps:
        fill = gap.fill_index
        if fill is None or fill > t or t - fill >= params.event_window:
            continue
        if fill - gap.index > params.fill_window:
            continue
        if latest is None or fill >= (latest.fill_index or 0):
            latest = gap
    return latest.direction if latest else 0


def _island_reversal(series: PriceSeries, gaps: list[Gap], t: int, params: GapParams) -> int:
    """返回近 event_window 日内确认的最近岛形反转：顶部 −1，底部 +1。

    第 j 根反向缺口确认岛形：同一窗口内存在第 i 根同向先行缺口（1 ≤ j−i ≤ island_max_bars），
    先行缺口在 j 之前未回补，且第 j 根整根 K 线位于孤岛 [i, j−1] 的价格范围之外。
    """
    highs, lows = series.highs, series.lows
    for k in range(len(gaps) - 1, -1, -1):
        exit_gap = gaps[k]
        j = exit_gap.index
        if t - j >= params.event_window:
            break
        for entry in reversed(gaps[:k]):
            i = entry.index
            if j - i > params.island_max_bars:
                break
            if entry.direction == exit_gap.direction or entry.filled_by(j - 1):
                continue
            if entry.direction > 0 and highs[j] < series.range_min("lows", i, j - 1):
                return -1
            if entry.direction < 0 and lows[j] > series.range_max("highs", i, j - 1):
                return 1
    return 0
