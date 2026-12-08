"""宽基 ETF 资金指标（国家队动向代理）：篮子定义与纯计算。

国家队（中央汇金、证金等）以宽基 ETF 为主要入场工具。本模块只把一篮子宽基 ETF 的份额
汇总成**市场级资金指标**，不把 ETF 当作研究对象或策略资产：

- 日频：各篮子分组的净申购额 ``etf_flow_<分组>`` 与份额市值 ``etf_mv_<分组>``（亿元），
  入 ``market_indicator``（分组 ``etf_flow``）；
- 半年度锚点：基金定期报告披露的机构持有比例 × 期末总份额 × 期末收盘价 = 机构持有市值，
  用来把日频累计净申购校准成持仓量估算；
- 分析：累计净申购的巅峰 / 波段（zigzag）与机构持有量估算。

口径：

- 份额单位万份、价格单位元，金额统一换算为亿元（万份 × 元 / 1e4）。
- 单日净申购 = (当日份额 − 上一可得份额) × 当日收盘价。份额缺口按上一可得份额结转，累计值
  守恒；窗口内上市的 ETF 首日份额全部计为流入（首发募集），窗口起点已存在的 ETF 首个观测
  只作基准。
- 最近 ``RECENT_COMPLETE_DAYS`` 个交易日里任一已上市 ETF 缺份额时，该日不出值（上游尚未
  发布，等下次同步补齐）；更早的缺口按结转处理，避免个别 ETF 停更后整组永远不出值。
- 份额折算 / 合并不是资金流动：份额单日跳变超过 1.5 倍、且同日或随后两个收盘日内价格按
  近似倒数跳变时，按价格跳变反推折算比例，把折算前后的份额与价格换算到同一单位再计算。
  Tushare 的份额常比价格早一个交易日反映折算，所以份额大幅跳变后若还没有两个后续收盘观测，
  从该日起暂不出值，等确认是折算还是真实申赎后再写入。
- 机构持有量估算：锚点日 a 的非机构部分只随价格漂移，a 之后的份额增减全部计入机构，即
  ``估算(t) = 市值(t) − (市值(a) − 机构市值(a)) × R``，``R = (市值(t) − Σ净申购(a, t]) / 市值(a)``，
  结果截断在 [0, 市值(t)]。这是上界式近似：散户、保险等的申赎也被算作机构。
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from math import log, prod

from quant_etf_api.domain.market_data.indicators import ETF_FLOW_BUCKETS as ETF_BUCKETS
from quant_etf_api.domain.market_data.indicators import ETF_FLOW_TOTAL as TOTAL_BUCKET
from quant_etf_api.domain.market_data.indicators import MarketIndicatorPoint

#: 篮子成员：Tushare 代码 → 分组。取各宽基指数规模最大、定期报告前十大持有人里有汇金系的 ETF。
BROAD_ETFS: dict[str, str] = {
    "510300.SH": "hs300",  # 华泰柏瑞沪深300ETF
    "510310.SH": "hs300",  # 易方达沪深300ETF
    "159919.SZ": "hs300",  # 嘉实沪深300ETF
    "510330.SH": "hs300",  # 华夏沪深300ETF
    "510050.SH": "sz50",  # 华夏上证50ETF
    "510500.SH": "zz500",  # 南方中证500ETF
    "512100.SH": "zz1000",  # 南方中证1000ETF
    "159845.SZ": "zz1000",  # 华夏中证1000ETF
    "560010.SH": "zz1000",  # 广发中证1000ETF
    "588000.SH": "kc50",  # 华夏上证科创板50ETF
    "588080.SH": "kc50",  # 易方达上证科创板50ETF
    "159915.SZ": "cyb",  # 易方达创业板ETF
    "512050.SH": "a500",  # 华夏中证A500ETF
    "159338.SZ": "a500",  # 国泰中证A500ETF
    "563360.SH": "a500",  # 华泰柏瑞中证A500ETF
}

#: 最近若干交易日要求篮子份额齐全才出值
RECENT_COMPLETE_DAYS = 3

#: 万份 × 元 → 亿元
_WAN_YUAN_PER_YI = 1e4
#: 份额单日变化超过该倍数（或低于其倒数）才检查是否为份额折算
_CONVERSION_SHARE_RATIO = 1.5
#: 份额比例 × 价格比例偏离 1 不超过该倍数视为折算（容纳当日真实申赎与行情涨跌）
_CONVERSION_TOLERANCE = 1.2
#: 在份额跳变日及其后共几个收盘观测里找价格跳变
_CONVERSION_PRICE_LOOKAHEAD = 3
#: 一个自然年内观测覆盖率低于该比例视为上游缺数
_MIN_YEAR_COVERAGE = 0.9
#: 参与覆盖率检查的最少应有交易日数（更短的区段由最近交易日规则处理）
_MIN_COVERAGE_DAYS = 20


def coverage_gaps(
    observed: Iterable[date], trade_days: Sequence[date], since: date
) -> list[tuple[int, int, int]]:
    """按自然年检查观测覆盖，列出覆盖率不足的年份。

    上游偶尔对整段区间返回空结果；按上一份额结转会把缺口期间的申赎全部记到恢复那天，
    所以同步前用它判断数据是否完整。

    Args:
        observed: 有观测的交易日。
        trade_days: 应检查的交易日。
        since: 起点（上市日或窗口首日），更早的交易日不检查。

    Returns:
        (年份, 应有交易日数, 实有观测数)，只含应有交易日不少于 20 天且覆盖率低于 90% 的年份。
    """
    observed_days = set(observed)
    expected: dict[int, int] = {}
    got: dict[int, int] = {}
    for day in trade_days:
        if day < since:
            continue
        expected[day.year] = expected.get(day.year, 0) + 1
        if day in observed_days:
            got[day.year] = got.get(day.year, 0) + 1
    return [
        (year, count, got.get(year, 0))
        for year, count in sorted(expected.items())
        if count >= _MIN_COVERAGE_DAYS and got.get(year, 0) < _MIN_YEAR_COVERAGE * count
    ]


@dataclass(frozen=True)
class ShareConversion:
    """一次份额折算 / 合并：份额与价格按同一比例反向跳变，不是资金流动。

    Attributes:
        share_day: 份额跳变日。
        price_day: 价格跳变日（等于或晚于份额跳变日）。
        factor: 新份额 / 旧份额，按价格跳变反推（价格比例的倒数）。
    """

    share_day: date
    price_day: date
    factor: float


def detect_share_conversions(
    shares: Mapping[date, float], closes: Mapping[date, float]
) -> tuple[list[ShareConversion], date | None]:
    """识别一只 ETF 的份额折算，并返回尚无法确认的最早份额跳变日。

    Args:
        shares: {交易日: 份额}。
        closes: {交易日: 收盘价}。

    Returns:
        (折算列表, 待确认起点)。份额大幅跳变但后续收盘观测不足、无法判断是折算还是真实申赎时，
        待确认起点为该跳变日，否则为 None。
    """
    share_days = sorted(day for day, value in shares.items() if value > 0)
    close_days = sorted(day for day, value in closes.items() if value > 0)
    conversions: list[ShareConversion] = []
    pending: date | None = None
    for previous_day, day in zip(share_days, share_days[1:], strict=False):
        ratio = shares[day] / shares[previous_day]
        if 1 / _CONVERSION_SHARE_RATIO <= ratio <= _CONVERSION_SHARE_RATIO:
            continue
        first = bisect_left(close_days, day)
        match: ShareConversion | None = None
        for j in range(max(first, 1), min(first + _CONVERSION_PRICE_LOOKAHEAD, len(close_days))):
            price_ratio = closes[close_days[j]] / closes[close_days[j - 1]]
            if abs(log(price_ratio * ratio)) < log(_CONVERSION_TOLERANCE):
                match = ShareConversion(day, close_days[j], 1 / price_ratio)
                break
        if match is not None:
            conversions.append(match)
        elif len(close_days) - bisect_right(close_days, day) < _CONVERSION_PRICE_LOOKAHEAD - 1:
            pending = day if pending is None else min(pending, day)
    return conversions, pending


def adjust_for_conversions(
    shares: Mapping[date, float],
    closes: Mapping[date, float],
    conversions: Sequence[ShareConversion],
) -> tuple[dict[date, float], dict[date, float]]:
    """把份额与价格换算回首次折算前的单位，使份额 × 价格与份额变动 × 价格都不受折算影响。

    Args:
        shares: {交易日: 份额}。
        closes: {交易日: 收盘价}。
        conversions: ``detect_share_conversions`` 的结果。

    Returns:
        (换算后的份额, 换算后的收盘价)。
    """
    if not conversions:
        return dict(shares), dict(closes)
    adjusted_shares = {
        day: value / prod(c.factor for c in conversions if c.share_day <= day)
        for day, value in shares.items()
    }
    adjusted_closes = {
        day: value * prod(c.factor for c in conversions if c.price_day <= day)
        for day, value in closes.items()
    }
    return adjusted_shares, adjusted_closes


def flow_code(bucket: str) -> str:
    """分组净申购指标代码。"""
    return f"etf_flow_{bucket}"


def mv_code(bucket: str) -> str:
    """分组份额市值指标代码。"""
    return f"etf_mv_{bucket}"


def all_buckets() -> list[str]:
    """全部分组代码（含合计，合计在最前）。"""
    return [TOTAL_BUCKET, *ETF_BUCKETS]


def bucket_label(bucket: str) -> str:
    """分组中文名。"""
    return "宽基合计" if bucket == TOTAL_BUCKET else ETF_BUCKETS[bucket]


def compute_flow_points(
    shares: Mapping[str, Mapping[date, float]],
    closes: Mapping[str, Mapping[date, float]],
    trade_days: Sequence[date],
    start: date,
    *,
    listed_in_window: frozenset[str] = frozenset(),
    source: str = "tushare",
) -> list[MarketIndicatorPoint]:
    """由篮子 ETF 的逐日份额与收盘价计算各分组净申购与份额市值。

    Args:
        shares: ETF 代码 → {交易日: 份额（万份）}，应覆盖 start 之前至少一个交易日作基准。
        closes: ETF 代码 → {交易日: 收盘价（元）}。
        trade_days: 窗口内交易日（升序，首日早于 start）。
        start: 输出起点（含）；早于它的交易日只用作基准。
        listed_in_window: 在窗口内上市的 ETF，其首个份额观测计为流入。
        source: 写入的来源标识。

    Returns:
        ``etf_flow_*`` / ``etf_mv_*`` 观测点（亿元），按交易日升序。
    """
    days = sorted(trade_days)
    if not days:
        return []
    # 份额折算换算到同一单位；尚无法确认的大幅跳变日起暂不出值
    pending_from: date | None = None
    adjusted: dict[str, dict[date, float]] = {}
    adjusted_closes: dict[str, dict[date, float]] = {}
    for code, series in shares.items():
        code_closes = closes.get(code, {})
        conversions, pending = detect_share_conversions(series, code_closes)
        adjusted[code], adjusted_closes[code] = adjust_for_conversions(
            series, code_closes, conversions
        )
        if pending is not None:
            pending_from = pending if pending_from is None else min(pending_from, pending)
    shares, closes = adjusted, adjusted_closes
    first_seen = {code: min(series) for code, series in shares.items() if series}
    recent = set(days[-RECENT_COMPLETE_DAYS:])
    last_share: dict[str, float] = {}
    last_close: dict[str, float] = {}
    points: list[MarketIndicatorPoint] = []
    for day in days:
        flows = {bucket: 0.0 for bucket in ETF_BUCKETS}
        values = {bucket: 0.0 for bucket in ETF_BUCKETS}
        observed_any = False
        missing_recent = False
        for code, bucket in BROAD_ETFS.items():
            todays_close = closes.get(code, {}).get(day)
            if todays_close is not None:
                last_close[code] = todays_close
            if code not in first_seen or first_seen[code] > day:
                continue
            close = last_close.get(code)
            share = shares[code].get(day)
            if share is None:
                # 已上市却缺当日份额：近期视为上游未发布，更早按上一可得份额结转
                missing_recent = missing_recent or day in recent
                previous = last_share.get(code)
                if previous is not None and close is not None:
                    values[bucket] += previous * close / _WAN_YUAN_PER_YI
                continue
            observed_any = True
            previous = last_share.get(code)
            if close is not None:
                if previous is not None:
                    flows[bucket] += (share - previous) * close / _WAN_YUAN_PER_YI
                elif code in listed_in_window:
                    flows[bucket] += share * close / _WAN_YUAN_PER_YI
                values[bucket] += share * close / _WAN_YUAN_PER_YI
            last_share[code] = share
        if day < start or not observed_any or missing_recent:
            continue
        if pending_from is not None and day >= pending_from:
            break
        for bucket in ETF_BUCKETS:
            points.append(MarketIndicatorPoint(flow_code(bucket), day, flows[bucket], source))
            points.append(MarketIndicatorPoint(mv_code(bucket), day, values[bucket], source))
        points.append(
            MarketIndicatorPoint(flow_code(TOTAL_BUCKET), day, sum(flows.values()), source)
        )
        points.append(
            MarketIndicatorPoint(mv_code(TOTAL_BUCKET), day, sum(values.values()), source)
        )
    return points


@dataclass(frozen=True)
class EtfHolderStructure:
    """一只 ETF 在一个报告期的持有人结构（基金半年报 / 年报披露）。

    Attributes:
        ts_code: Tushare 代码，如 510300.SH。
        period_end: 报告期末（6 月 30 日或 12 月 31 日）。
        inst_ratio: 机构持有比例（0–1）。
        total_share: 期末总份额（亿份）。
        period_close: 期末（不晚于报告期末的最近交易日）收盘价（元）；未取到时为 None。
        source: 数据来源。
    """

    ts_code: str
    period_end: date
    inst_ratio: float
    total_share: float
    period_close: float | None
    source: str


def close_on_or_before(day: date, closes: Mapping[date, float]) -> float | None:
    """取不晚于 day 的最近收盘价（报告期末可能是非交易日）。

    Args:
        day: 目标日期。
        closes: {交易日: 收盘价}。

    Returns:
        收盘价；没有不晚于 day 的观测时为 None。
    """
    candidates = [observed for observed in closes if observed <= day]
    return closes[max(candidates)] if candidates else None


def is_report_period_end(day: date) -> bool:
    """是否为半年报 / 年报报告期末（6 月 30 日或 12 月 31 日）。

    东方财富持有人结构表还会列出基金成立日的认购结构，那一行不是定期报告、当天也没有
    二级市场收盘价，不能作为锚点。
    """
    return (day.month, day.day) in {(6, 30), (12, 31)}


def latest_due_period(today: date) -> date:
    """当前应已披露的最近报告期：年报 3 月底、半年报 8 月底前披露完毕。

    Args:
        today: 当前业务日期。

    Returns:
        已过披露期限的最近报告期末。
    """
    if (today.month, today.day) >= (9, 1):
        return date(today.year, 6, 30)
    if (today.month, today.day) >= (4, 1):
        return date(today.year - 1, 12, 31)
    return date(today.year - 1, 6, 30)


def anchor_values(rows: Sequence[EtfHolderStructure]) -> dict[str, list[tuple[date, float]]]:
    """按分组汇总各报告期的机构持有市值（亿元）。

    机构持有市值 = 机构持有比例 × 期末总份额（亿份）× 期末收盘价；缺期末收盘价或不在篮子
    里的行跳过。

    Args:
        rows: 持有人结构行。

    Returns:
        分组代码（含 ``total``）→ [(报告期末, 机构持有市值)]，按报告期升序。
    """
    totals: dict[str, dict[date, float]] = {}
    for row in rows:
        bucket = BROAD_ETFS.get(row.ts_code)
        if bucket is None or row.period_close is None:
            continue
        value = row.inst_ratio * row.total_share * row.period_close
        for key in (bucket, TOTAL_BUCKET):
            by_period = totals.setdefault(key, {})
            by_period[row.period_end] = by_period.get(row.period_end, 0.0) + value
    return {key: sorted(by_period.items()) for key, by_period in totals.items()}


#: 报告期末与其映射交易日之间允许的最大间隔（自然日，覆盖长假）
_ANCHOR_MAX_GAP_DAYS = 10


def map_anchor_days(
    anchors: Sequence[tuple[date, float]], trade_days: Sequence[date]
) -> list[tuple[date, date, float]]:
    """把报告期末映射到不晚于它的最近交易日（报告期末可能是非交易日）。

    Args:
        anchors: (报告期末, 机构持有市值)。
        trade_days: 有份额市值的交易日（升序）。

    Returns:
        (报告期末, 映射交易日, 机构持有市值)；最近交易日距报告期末超过
        ``_ANCHOR_MAX_GAP_DAYS`` 天（序列尚未覆盖）的锚点丢弃。
    """
    days = sorted(trade_days)
    out: list[tuple[date, date, float]] = []
    for period_end, value in anchors:
        candidates = [day for day in days if day <= period_end]
        if not candidates:
            continue
        mapped = candidates[-1]
        if (period_end - mapped).days <= _ANCHOR_MAX_GAP_DAYS:
            out.append((period_end, mapped, value))
    return out


def cumulative(flows: Sequence[tuple[date, float]]) -> list[tuple[date, float]]:
    """逐日净申购 → 累计净申购（以窗口首日为 0 起点累加）。"""
    total = 0.0
    out: list[tuple[date, float]] = []
    for day, value in flows:
        total += value
        out.append((day, total))
    return out


def estimate_institutional(
    mv: Sequence[tuple[date, float]],
    flows: Sequence[tuple[date, float]],
    anchors: Sequence[tuple[date, float]],
) -> list[tuple[date, float | None]]:
    """用半年度锚点把逐日份额市值与净申购校准成机构持有市值估算（亿元）。

    Args:
        mv: 逐日份额市值（升序）。
        flows: 逐日净申购（与 mv 同一组交易日）。
        anchors: (锚点交易日, 机构持有市值)，锚点交易日须出现在 mv 中；按日期升序。

    Returns:
        与 mv 同长的 (交易日, 估算值)；首个锚点之前、或锚点日市值不为正时为 None。
    """
    flow_by_day = dict(flows)
    mv_by_day = dict(mv)
    usable = [(day, value) for day, value in anchors if mv_by_day.get(day, 0.0) > 0]
    out: list[tuple[date, float | None]] = []
    anchor_index = -1
    since_anchor = 0.0
    for day, value in mv:
        while anchor_index + 1 < len(usable) and usable[anchor_index + 1][0] <= day:
            anchor_index += 1
            since_anchor = 0.0
        if anchor_index < 0:
            out.append((day, None))
            continue
        anchor_day, inst = usable[anchor_index]
        if day > anchor_day:
            since_anchor += flow_by_day.get(day, 0.0)
        base_mv = mv_by_day[anchor_day]
        drift = (value - since_anchor) / base_mv
        estimate = value - (base_mv - inst) * drift
        out.append((day, min(max(estimate, 0.0), value)))
    return out


@dataclass(frozen=True)
class Wave:
    """累计净申购的一个波段。

    Attributes:
        start_date: 起点交易日。
        end_date: 终点交易日。
        start_value: 起点累计值（亿元）。
        end_value: 终点累计值（亿元）。
    """

    start_date: date
    end_date: date
    start_value: float
    end_value: float

    @property
    def change(self) -> float:
        """波段增减（亿元）。"""
        return self.end_value - self.start_value


def zigzag_waves(series: Sequence[tuple[date, float]], threshold: float) -> list[Wave]:
    """按摆动阈值切分累计序列的加减仓波段。

    相邻拐点之间的摆动不小于阈值才确认拐点；最后一段从最后确认的拐点延伸到序列末尾
    （未达阈值时也列出，表示进行中）。

    Args:
        series: (交易日, 累计值)，升序。
        threshold: 摆动阈值（亿元，正数）。

    Returns:
        按时间顺序的波段列表；序列为空时返回空列表。

    Raises:
        ValueError: 阈值不为正。
    """
    if threshold <= 0:
        raise ValueError("波段阈值必须为正数")
    if not series:
        return []
    pivots: list[tuple[date, float]] = [series[0]]
    direction = 0
    extreme = series[0]
    for day, value in series[1:]:
        if direction == 0:
            # 首个拐点固定为序列起点，摆动达到阈值才确定初始方向
            if abs(value - pivots[0][1]) >= threshold:
                direction = 1 if value > pivots[0][1] else -1
                extreme = (day, value)
            continue
        if (direction == 1 and value > extreme[1]) or (direction == -1 and value < extreme[1]):
            extreme = (day, value)
        elif abs(extreme[1] - value) >= threshold:
            pivots.append(extreme)
            direction = -direction
            extreme = (day, value)
    if direction != 0 and extreme[0] != pivots[-1][0]:
        pivots.append(extreme)
    if series[-1][0] != pivots[-1][0]:
        pivots.append(series[-1])
    return [
        Wave(start[0], end[0], start[1], end[1])
        for start, end in zip(pivots[:-1], pivots[1:], strict=True)
    ]
