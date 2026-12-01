"""由已确认摆动点聚类形成的水平支撑与阻挡区域。

口径：
- 区域：固定窗口内已确认的摆动高点（取最高价）与摆动低点（取最低价）按价格升序贪心聚类，
  与当前簇均价偏离不超过 tolerance_pct 即并入。区域中心为簇均价，触达次数为簇内摆动点数。
- 起源：区域中最早的摆动点为高点即阻挡（价格起初在下方），为低点即支撑（价格起初在上方）。
- 穿越：区域首个摆动点确认之后，收盘价越过中心价 break_pct 以上并站到与当前所在侧相反的一侧。
- 角色状态：最近一次被穿越的区域，向上穿越且收盘仍在中心价之上记 +1（阻挡转支撑），
  向下穿越且收盘仍在中心价之下记 -1（支撑转阻挡），否则记 0。
"""

from __future__ import annotations

from dataclasses import dataclass

from quant_etf_api.domain.technical.series import PriceSeries, confirmed_pivots, window_start

LEVEL_OUTPUTS = (
    "support_distance_pct",
    "resistance_distance_pct",
    "support_touches",
    "resistance_touches",
    "breakout_distance_pct",
    "role_state",
)


@dataclass(frozen=True)
class LevelParams:
    """水平区域判定参数。

    Attributes:
        window: 固定尾部窗口长度（交易日）。
        span: 摆动点左右跨度。
        tolerance_pct: 聚类与触达容差（%）。
        break_pct: 收盘穿越幅度（%）。
    """

    window: int = 250
    span: int = 5
    tolerance_pct: float = 1.5
    break_pct: float = 2.0

    def __post_init__(self) -> None:
        """校验参数。

        Raises:
            ValueError: 参数越界。
        """
        if self.span < 1 or self.window < 4 * self.span + 2:
            raise ValueError("水平区域窗口至少需要容纳两个摆动点")
        if self.tolerance_pct <= 0 or self.break_pct <= 0:
            raise ValueError("容差与穿越幅度必须为正")


@dataclass(frozen=True)
class LevelZone:
    """一个水平价格区域。

    Attributes:
        center: 中心价（簇均价）。
        low: 簇内最低价。
        high: 簇内最高价。
        pivots: 簇内摆动点下标（升序）。
        origin: 起源，+1 为支撑（首个摆动点是低点），-1 为阻挡。
        established_idx: 区域首个摆动点的确认下标。
        last_cross_idx: 最近一次穿越下标；未穿越为 None。
        cross_dir: 最近一次穿越方向，+1 向上、-1 向下、0 未穿越。
    """

    center: float
    low: float
    high: float
    pivots: tuple[int, ...]
    origin: int
    established_idx: int
    last_cross_idx: int | None
    cross_dir: int

    @property
    def touches(self) -> int:
        """区域确认触达次数。"""
        return len(self.pivots)


@dataclass(frozen=True)
class LevelState:
    """目标日 t 的水平区域状态。

    Attributes:
        zones: 窗口内全部区域（按中心价升序）。
        support: 收盘价下方（含等于）最近的区域。
        resistance: 收盘价上方最近的区域。
        crossed: 最近一次被穿越的区域。
        t: 目标日下标。
    """

    zones: tuple[LevelZone, ...]
    support: LevelZone | None
    resistance: LevelZone | None
    crossed: LevelZone | None
    t: int


def _cluster(
    points: list[tuple[int, float, int]], tolerance_pct: float
) -> list[list[tuple[int, float, int]]]:
    """按价格贪心聚类摆动点。

    Args:
        points: (下标, 价格, 类型) 列表，类型 +1 为低点、-1 为高点。
        tolerance_pct: 聚类容差（%）。

    Returns:
        聚类结果，每簇为摆动点列表。
    """
    clusters: list[list[tuple[int, float, int]]] = []
    total = 0.0
    for point in sorted(points, key=lambda item: (item[1], item[0])):
        if clusters:
            mean = total / len(clusters[-1])
            if abs(point[1] / mean - 1.0) * 100.0 <= tolerance_pct:
                clusters[-1].append(point)
                total += point[1]
                continue
        clusters.append([point])
        total = point[1]
    return clusters


def _scan_cross(
    series: PriceSeries,
    center: float,
    origin: int,
    begin: int,
    t: int,
    break_pct: float,
) -> tuple[int | None, int]:
    """扫描区域确认后的最近一次穿越。

    Args:
        series: 价格序列。
        center: 区域中心价。
        origin: 起始所在侧（+1 价格在上方，-1 在下方）。
        begin: 扫描起点（含）。
        t: 目标日下标。
        break_pct: 穿越幅度（%）。

    Returns:
        (最近一次穿越下标, 方向)；未穿越返回 (None, 0)。
    """
    if begin > t:
        return None, 0
    upper = center * (1.0 + break_pct / 100.0)
    lower = center * (1.0 - break_pct / 100.0)
    # 区间极值无法到达对侧时不可能发生任何穿越，免去逐日扫描
    if origin < 0 and series.range_max("closes", begin, t) <= upper:
        return None, 0
    if origin > 0 and series.range_min("closes", begin, t) >= lower:
        return None, 0
    side = origin
    last_idx: int | None = None
    last_dir = 0
    for j in range(begin, t + 1):
        close = series.closes[j]
        state = 1 if close > upper else (-1 if close < lower else 0)
        if state != 0 and state != side:
            side = state
            last_idx = j
            last_dir = state
    return last_idx, last_dir


def compute_levels(series: PriceSeries, t: int, params: LevelParams) -> LevelState | None:
    """计算目标日 t 的水平区域状态。

    Args:
        series: 价格序列。
        t: 目标日下标。
        params: 判定参数。

    Returns:
        水平区域状态；窗口数据不足时返回 None。
    """
    start = window_start(t, params.window)
    if start is None:
        return None
    pivot_highs, pivot_lows = series.pivots(params.span)
    points = [
        (i, series.highs[i], -1) for i in confirmed_pivots(pivot_highs, start, t, params.span)
    ]
    points += [(i, series.lows[i], 1) for i in confirmed_pivots(pivot_lows, start, t, params.span)]
    zones: list[LevelZone] = []
    for cluster in _cluster(points, params.tolerance_pct):
        prices = [p[1] for p in cluster]
        center = sum(prices) / len(prices)
        first = min(cluster, key=lambda item: item[0])
        established = first[0] + params.span
        cross_idx, cross_dir = _scan_cross(
            series, center, first[2], established + 1, t, params.break_pct
        )
        zones.append(
            LevelZone(
                center=center,
                low=min(prices),
                high=max(prices),
                pivots=tuple(sorted(p[0] for p in cluster)),
                origin=first[2],
                established_idx=established,
                last_cross_idx=cross_idx,
                cross_dir=cross_dir,
            )
        )
    close = series.closes[t]
    below = [z for z in zones if z.center <= close]
    above = [z for z in zones if z.center > close]
    crossed = [z for z in zones if z.last_cross_idx is not None]
    return LevelState(
        zones=tuple(zones),
        support=max(below, key=lambda z: z.center) if below else None,
        resistance=min(above, key=lambda z: z.center) if above else None,
        crossed=max(crossed, key=lambda z: (z.last_cross_idx or 0, z.center)) if crossed else None,
        t=t,
    )


def role_state(series: PriceSeries, state: LevelState) -> int:
    """返回最近被穿越区域的角色状态（+1 / -1 / 0）。

    Args:
        series: 价格序列。
        state: 目标日水平区域状态。

    Returns:
        角色状态数值。
    """
    zone = state.crossed
    if zone is None:
        return 0
    close = series.closes[state.t]
    if zone.cross_dir > 0 and close > zone.center:
        return 1
    if zone.cross_dir < 0 and close < zone.center:
        return -1
    return 0


def level_outputs(series: PriceSeries, state: LevelState) -> dict[str, float | None]:
    """把水平区域状态换算为数值输出分量。

    Args:
        series: 价格序列。
        state: 目标日水平区域状态。

    Returns:
        分量名到数值的映射，键见 LEVEL_OUTPUTS；不存在对应区域的分量为 None。
    """
    close = series.closes[state.t]
    support = state.support
    resistance = state.resistance
    crossed = state.crossed
    return {
        "support_distance_pct": (close / support.center - 1.0) * 100.0 if support else None,
        "resistance_distance_pct": (
            (resistance.center / close - 1.0) * 100.0 if resistance else None
        ),
        "support_touches": float(support.touches) if support else 0.0,
        "resistance_touches": float(resistance.touches) if resistance else 0.0,
        "breakout_distance_pct": (close / crossed.center - 1.0) * 100.0 if crossed else None,
        "role_state": float(role_state(series, state)),
    }
