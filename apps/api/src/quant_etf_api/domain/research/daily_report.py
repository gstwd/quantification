"""每日市场简报的情绪分位与异动分类纯计算。"""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any


@dataclass(frozen=True)
class SentimentObservation:
    """计算情绪温度所需的单日观测值。"""

    trade_date: date
    breadth_pct: float
    median_change_pct: float
    limit_spread_pct: float
    activity_pct: float
    put_call_ratio: float


@dataclass(frozen=True)
class SentimentResult:
    """情绪温度及其五个历史分位。"""

    score: float
    breadth_percentile: float
    median_percentile: float
    limit_percentile: float
    activity_percentile: float
    pcr_inverse_percentile: float


SENTIMENT_WEIGHTS = {
    "breadth": 0.30,
    "median": 0.25,
    "limit": 0.20,
    "activity": 0.15,
    "pcr": 0.10,
}


def build_sentiment_observations(
    stats: list[dict[str, Any]],
    limit_map: Mapping[date, tuple[int, int]],
    pcr_map: Mapping[date, float],
) -> list[SentimentObservation]:
    """把日频行情、涨跌停和 PCR 转换为情绪观测序列。

    Args:
        stats: 按交易日升序的市场聚合行。
        limit_map: 交易日到涨跌停家数的映射。
        pcr_map: 交易日到期权 PCR 的映射。

    Returns:
        可用于历史分位计算的观测列表。
    """
    amount_values = [float(row["turnover_billion"] or 0) for row in stats]
    observations: list[SentimentObservation] = []
    for index, row in enumerate(stats):
        day = row["trade_date"]
        if day not in pcr_map or index < 20:
            continue
        prior = amount_values[max(0, index - 20) : index]
        prior_avg = sum(prior) / len(prior) if prior else 0.0
        activity = (amount_values[index] / prior_avg - 1) * 100 if prior_avg else 0.0
        total = int(row["total"] or 0)
        breadth = int(row["advances"] or 0) / total * 100 if total else 0.0
        limit_up, limit_down = limit_map.get(day, (0, 0))
        observations.append(
            SentimentObservation(
                trade_date=day,
                breadth_pct=breadth,
                median_change_pct=float(row["median_change_pct"] or 0),
                limit_spread_pct=(limit_up - limit_down) / total * 100 if total else 0.0,
                activity_pct=activity,
                put_call_ratio=pcr_map[day],
            )
        )
    return observations


def percentile_rank(values: list[float], current: float) -> float:
    """按 PostgreSQL ``percent_rank`` 的近似口径计算当前值历史分位。

    Args:
        values: 历史样本（包含当前值）。
        current: 当前值。

    Returns:
        0 至 100 的分位值。

    Raises:
        ValueError: 历史样本为空时抛出。
    """
    if not values:
        raise ValueError("情绪分位计算至少需要一个历史样本")
    ordered = sorted(values)
    if len(ordered) == 1:
        return 100.0
    rank = bisect_left(ordered, current)
    return round(rank / (len(ordered) - 1) * 100, 1)


def calculate_sentiment(observations: list[SentimentObservation], target_date: date) -> SentimentResult:
    """计算目标日的五因子情绪温度。

    Args:
        observations: 截至目标日的历史观测，最多使用最近 252 个。
        target_date: 目标交易日。

    Returns:
        情绪总分与各分项历史分位。

    Raises:
        ValueError: 目标日不存在或历史为空时抛出。
    """
    sample = observations[-252:]
    target = next((item for item in sample if item.trade_date == target_date), None)
    if target is None:
        raise ValueError(f"目标日 {target_date} 缺少情绪观测")
    breadth = percentile_rank([item.breadth_pct for item in sample], target.breadth_pct)
    median = percentile_rank(
        [item.median_change_pct for item in sample], target.median_change_pct
    )
    limit = percentile_rank(
        [item.limit_spread_pct for item in sample], target.limit_spread_pct
    )
    activity = percentile_rank(
        [item.activity_pct for item in sample], target.activity_pct
    )
    pcr = 100.0 - percentile_rank(
        [item.put_call_ratio for item in sample], target.put_call_ratio
    )
    score = round(
        breadth * SENTIMENT_WEIGHTS["breadth"]
        + median * SENTIMENT_WEIGHTS["median"]
        + limit * SENTIMENT_WEIGHTS["limit"]
        + activity * SENTIMENT_WEIGHTS["activity"]
        + pcr * SENTIMENT_WEIGHTS["pcr"],
        1,
    )
    return SentimentResult(
        score=score,
        breadth_percentile=breadth,
        median_percentile=median,
        limit_percentile=limit,
        activity_percentile=activity,
        pcr_inverse_percentile=pcr,
    )


def sentiment_state(score: float) -> tuple[str, str]:
    """把情绪温度映射为固定五档状态。

    Args:
        score: 0 至 100 的情绪温度。

    Returns:
        状态代码与中文标签。
    """
    if score < 20:
        return "freezing", "冰点"
    if score < 45:
        return "cold", "偏冷"
    if score < 65:
        return "neutral", "中性"
    if score < 85:
        return "hot", "偏热"
    return "boiling", "沸点"


STOCK_ANOMALY_MIN_1D_PCT = 5.0
STOCK_ANOMALY_MIN_5D_PCT = 15.0
INDEX_ANOMALY_MIN_1D_PCT = 2.0
INDEX_ANOMALY_MIN_RELATIVE_PP = 1.5
INDEX_ANOMALY_MIN_5D_PCT = 5.0
ANOMALY_CLUSTER_MIN_COUNT = 3
ANOMALY_CLUSTER_LIMIT = 5


def anomaly_score(change_1d_pct: float, change_5d_pct: float, relative_pct: float) -> float:
    """异动强度：单日与半个五日幅度取大者，加上一半相对超额。"""
    return max(abs(change_1d_pct), abs(change_5d_pct) / 2) + abs(relative_pct) / 2


def is_stock_anomaly(change_1d_pct: float, change_5d_pct: float) -> bool:
    """个股入选门槛：单日 ≥5% 或五日 ≥15%（按绝对值）。"""
    return (
        abs(change_1d_pct) >= STOCK_ANOMALY_MIN_1D_PCT
        or abs(change_5d_pct) >= STOCK_ANOMALY_MIN_5D_PCT
    )


def is_index_anomaly(change_1d_pct: float, change_5d_pct: float, relative_pct: float) -> bool:
    """指数入选门槛：单日 ≥2%、相对沪深300 ≥1.5pp 或五日 ≥5%（按绝对值）。"""
    return (
        abs(change_1d_pct) >= INDEX_ANOMALY_MIN_1D_PCT
        or abs(relative_pct) >= INDEX_ANOMALY_MIN_RELATIVE_PP
        or abs(change_5d_pct) >= INDEX_ANOMALY_MIN_5D_PCT
    )


def cluster_anomalies(items: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """把过门槛的个股异动按行业与主题聚合。

    每只股票计入所属行业与全部主题；只保留只数不少于 ``ANOMALY_CLUSTER_MIN_COUNT`` 的组，
    按只数、平均单日涨跌幅绝对值降序取前 ``ANOMALY_CLUSTER_LIMIT`` 组。代表个股按异动强度取前 3。

    Args:
        items: 含 name、industry、themes、change_1d_pct、change_5d_pct、relative_pct 的个股异动。

    Returns:
        聚集组列表。
    """
    groups: dict[tuple[str, str], list[Mapping[str, Any]]] = {}
    for item in items:
        if item.get("industry"):
            groups.setdefault(("industry", str(item["industry"])), []).append(item)
        for theme in item.get("themes") or []:
            groups.setdefault(("theme", str(theme)), []).append(item)
    result: list[dict[str, Any]] = []
    for (dimension, name), members in groups.items():
        if len(members) < ANOMALY_CLUSTER_MIN_COUNT:
            continue
        ranked = sorted(
            members,
            key=lambda row: anomaly_score(
                float(row["change_1d_pct"]), float(row["change_5d_pct"]), float(row["relative_pct"])
            ),
            reverse=True,
        )
        result.append(
            {
                "dimension": dimension,
                "name": name,
                "count": len(members),
                "up_count": sum(1 for row in members if float(row["change_1d_pct"]) > 0),
                "down_count": sum(1 for row in members if float(row["change_1d_pct"]) < 0),
                "avg_change_1d_pct": round(
                    sum(float(row["change_1d_pct"]) for row in members) / len(members), 2
                ),
                "avg_change_5d_pct": round(
                    sum(float(row["change_5d_pct"]) for row in members) / len(members), 2
                ),
                "sample_names": [str(row["name"]) for row in ranked[:3]],
            }
        )
    result.sort(key=lambda row: (-row["count"], -abs(row["avg_change_1d_pct"]), row["name"]))
    return result[:ANOMALY_CLUSTER_LIMIT]


def classify_anomaly(change_1d_pct: float, change_5d_pct: float, relative_pct: float) -> str:
    """按可解释规则给个股或指数异动命名。

    Args:
        change_1d_pct: 单日涨跌幅。
        change_5d_pct: 五日累计涨跌幅。
        relative_pct: 相对行业、主题或宽基的单日超额收益。

    Returns:
        中文异动标签。
    """
    if change_1d_pct <= -5 and change_5d_pct <= -15:
        return "弱势延续"
    if change_1d_pct <= -5 and relative_pct <= -5:
        return "高换手逆势回吐"
    if change_1d_pct >= 9 and change_5d_pct < 0:
        return "反弹未修复"
    if change_5d_pct >= 30:
        return "五日加速"
    if change_1d_pct >= 9 and change_5d_pct >= 10:
        return "趋势强化"
    if change_5d_pct >= 15:
        return "多日趋势"
    if change_1d_pct >= 9:
        return "单日跃升"
    return "相对异动"


@dataclass(frozen=True)
class AnomalyHistoryStat:
    """单个代码在回看窗口内的异动雷达上榜统计。"""

    code: str
    appearances: int
    consecutive_days: int
    first_seen_date: date | None


def summarize_anomaly_history(
    codes: list[str],
    window_dates: list[date],
    listed_by_date: Mapping[date, set[str]],
) -> list[AnomalyHistoryStat]:
    """统计异动代码在最近若干交易日已发布日报中的上榜次数与连续天数。

    连续天数从窗口最后一个交易日向前数，遇到未上榜或当日没有已发布日报即中断，
    避免把日报缺失的日子当成连续异动。

    Args:
        codes: 当日需要统计的异动代码。
        window_dates: 升序回看交易日，最后一个元素为报告日。
        listed_by_date: 交易日 → 当日已发布日报中上榜的代码集合；缺失表示当日无日报。

    Returns:
        与 ``codes`` 顺序一致的统计结果。
    """
    result: list[AnomalyHistoryStat] = []
    for code in codes:
        hits = [day for day in window_dates if code in listed_by_date.get(day, set())]
        consecutive = 0
        for day in reversed(window_dates):
            if code not in listed_by_date.get(day, set()):
                break
            consecutive += 1
        result.append(
            AnomalyHistoryStat(
                code=code,
                appearances=len(hits),
                consecutive_days=consecutive,
                first_seen_date=hits[0] if hits else None,
            )
        )
    return result


def summarize_report_trends(
    trade_dates: list[date],
    facts_by_date: Mapping[date, Mapping[str, Any]],
    *,
    leaderboard_limit: int = 15,
) -> dict[str, Any]:
    """把一段交易日内已发布日报的事实块汇总成跨日视图。

    连续上榜按交易日计算，缺少日报的交易日中断连续；观察项兑现只统计带
    ``watch_review`` 的 v2 事实块。

    Args:
        trade_dates: 升序交易日窗口。
        facts_by_date: 交易日 → 已发布日报事实块（缺报日不在其中）。
        leaderboard_limit: 反复异动榜条数。

    Returns:
        含 daily、recurring_anomalies、watch_review_counts、cluster_frequency 的字典。
    """
    daily: list[dict[str, Any]] = []
    listed: dict[str, list[date]] = {}
    latest: dict[str, Mapping[str, Any]] = {}
    review_counts: dict[str, int] = {}
    clusters: dict[tuple[str, str], list[int]] = {}
    for day in trade_dates:
        facts = facts_by_date.get(day)
        if facts is None:
            continue
        snapshot = facts.get("market_snapshot") or {}
        breadth = snapshot.get("breadth") or {}
        daily.append(
            {
                "trade_date": day,
                "sentiment_score": (facts.get("sentiment") or {}).get("score"),
                "advance_ratio_pct": breadth.get("advance_ratio_pct"),
                "turnover_billion": snapshot.get("turnover_billion"),
                "limit_up": breadth.get("limit_up"),
                "limit_down": breadth.get("limit_down"),
                "stock_anomalies": len(facts.get("stock_anomalies") or []),
            }
        )
        for item in [*(facts.get("stock_anomalies") or []), *(facts.get("index_anomalies") or [])]:
            code = str(item.get("code"))
            listed.setdefault(code, []).append(day)
            latest[code] = item
        for item in facts.get("watch_review") or []:
            status = str(item.get("status"))
            review_counts[status] = review_counts.get(status, 0) + 1
        for item in facts.get("anomaly_clusters") or []:
            key = (str(item.get("dimension")), str(item.get("name")))
            clusters.setdefault(key, []).append(int(item.get("count") or 0))
    position = {day: index for index, day in enumerate(trade_dates)}
    recurring: list[dict[str, Any]] = []
    for code, days in listed.items():
        longest = run = 0
        previous: int | None = None
        for day in days:
            index = position[day]
            run = run + 1 if previous is not None and index == previous + 1 else 1
            longest = max(longest, run)
            previous = index
        item = latest[code]
        recurring.append(
            {
                "code": code,
                "name": str(item.get("name") or code),
                "asset_type": str(item.get("asset_type") or "stock"),
                "appearances": len(days),
                "longest_streak": longest,
                "last_seen": days[-1],
                "last_label": str(item.get("anomaly_label") or ""),
                "last_change_5d_pct": item.get("change_5d_pct"),
            }
        )
    recurring.sort(key=lambda row: (-row["appearances"], -row["longest_streak"], row["code"]))
    frequency = [
        {
            "dimension": dimension,
            "name": name,
            "days": len(counts),
            "avg_count": round(sum(counts) / len(counts), 1),
        }
        for (dimension, name), counts in clusters.items()
    ]
    frequency.sort(key=lambda row: (-row["days"], -row["avg_count"], row["name"]))
    return {
        "daily": daily,
        "recurring_anomalies": [row for row in recurring if row["appearances"] >= 2][
            :leaderboard_limit
        ],
        "watch_review_counts": review_counts,
        "cluster_frequency": frequency[:10],
    }
