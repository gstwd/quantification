"""因子评估模块：IC/IR 分析与因子相关性矩阵。

提供因子效力评估的核心计算逻辑：
- Rank IC：因子值与下期收益的 Spearman 秩相关系数
- IC 时间序列与汇总统计（IC 均值、IC 标准差、IC_IR、t 统计量、IC>0 占比）
- 因子间截面 Rank 相关矩阵

**统计口径约定**

1. 横截面是"当日有该因子值的指数集合"。本系统只有 30 个指数（2020–2025 年
   长期只有 8 个），横截面过小时 Spearman 秩相关的取值粒度极粗（N=3 时只能取
   ±1/±0.5），因此有效 IC 要求横截面指数数量不少于 ``MIN_CROSS_SECTION_N``；
   不足的交易日既不进入序列也不进入汇总，但会计入 ``excluded_low_n_days``
   并在 ``insufficient_reason`` 中说明，绝不静默。
2. 前瞻收益按**观测交易日并集**对齐，并与 T 日决策、T+1 成交的执行时点一致：
   单因子 IC 取 ``close[T+1] → close[T+1+forward_days]``（研究统一的
   ``t_plus_1_close`` 口径），T→T+1 这一天策略无法持有，不计入收益。某指数若在
   入场日或离场日当天没有行情，则从当日横截面中剔除，而不是顺延到更晚的 bar ——
   否则同一横截面内各指数的收益窗口不一致。组合分数 IC 的收益窗口见
   :func:`analyze_backtest_score_ic`。
3. ``ic_ir`` 为未年化口径（``ic_mean / ic_std``），与用户手册阈值一致；
   显著性看 ``t_stat = ic_ir × sqrt(effective_n)``。
4. ``forward_days > 1`` 时相邻观测的前瞻窗口互相重叠，``ic_std`` 会低估真实
   波动，故汇总同时返回 ``effective_n = count // forward_days`` 与 ``overlap``，
   供使用者自行折价。
"""

from __future__ import annotations

import math
import warnings
from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from typing import Any

from scipy.stats import spearmanr
from sqlalchemy.orm import Session

from quant_etf_api.domain.common.enums import DEFAULT_EXECUTION_MODEL
from quant_etf_api.domain.portfolio.execution import EXECUTION_MODEL_OPEN
from quant_etf_api.factors.catalog import (
    FactorInstance,
    FactorTemplateRegistry,
    get_factor_template_registry,
)
from quant_etf_api.factors.compute import FactorComputeService, FactorMatrix
from quant_etf_api.infra.db.repositories.backtest import BacktestRepository
from quant_etf_api.infra.db.repositories.benchmark_index import BenchmarkIndexRepository
from quant_etf_api.infra.db.repositories.index_daily_bar import IndexDailyBarRepository

# 有效 Rank IC 所需的最小横截面指数数量
MIN_CROSS_SECTION_N: int = 20
# 组合分数 IC 的横截面是"当日真正参与评分的资产集合"（候选池 ∩ 通过过滤规则），
# 其规模由策略的标的范围与过滤设计决定，通常远小于指数池。沿用单因子的 20 会让
# 窄池策略（如 7 个标的的范围）永久拿不到任何 IC 证据，故设独立下限；小横截面的
# 秩相关粒度粗，显著性交给 t_stat（有效样本数已按前瞻期折算）判断。
MIN_SCORE_CROSS_SECTION_N: int = 5
# 前瞻取价窗口上限（自然日）。API 允许 forward_days ≤ 20，加上 T+1 入场约 30 个
# 自然日，60 天足以覆盖长假，且让区间末端缺少前瞻行情的日期自然被丢弃。
FORWARD_LOOKAHEAD_CALENDAR_DAYS: int = 60
# 单因子 IC 的入场延迟（交易日）：T 日收盘得到因子值，T+1 收盘才能成交
IC_ENTRY_LAG_DAYS: int = 1

# IC 观测状态：有效 / 横截面不足 / 缺少前瞻行情
STATUS_OK = "ok"
STATUS_LOW_N = "low_n"
STATUS_NO_FORWARD = "no_forward"


def _spearman(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    """计算 Spearman 秩相关系数并保留 4 位小数。

    Args:
        xs: 第一组数值。
        ys: 第二组数值，长度需与 ``xs`` 一致。

    Returns:
        秩相关系数（-1 到 1，保留 4 位小数）；样本不足或结果非有限值
        （常数输入导致未定义）时返回 None。
    """
    if len(xs) < 2 or len(xs) != len(ys):
        return None
    # 常数输入（横截面因子值恒定）时 spearman 会给出未定义的相关系数并告警，
    # 这属于预期情况，不污染日志
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        corr, _ = spearmanr(xs, ys)
    value = float(corr)
    if not math.isfinite(value):
        return None
    return round(value, 4)


def calc_rank_ic_from_values(
    factor_values: Mapping[str, float],
    forward_returns: Mapping[str, float],
    min_n: int = MIN_CROSS_SECTION_N,
) -> float | None:
    """由同日因子值与前瞻收益计算 Rank IC（纯函数）。

    Args:
        factor_values: 指数代码 → 因子值。
        forward_returns: 指数代码 → 前瞻收益率（量纲不影响秩相关）。
        min_n: 参与计算所需的最小配对样本数。

    Returns:
        Rank IC（保留 4 位小数）；配对样本少于 ``min_n`` 或相关未定义时返回 None。
    """
    paired_factor: list[float] = []
    paired_return: list[float] = []
    for code, value in factor_values.items():
        ret = forward_returns.get(code)
        if ret is None:
            continue
        paired_factor.append(value)
        paired_return.append(ret)
    if len(paired_factor) < min_n:
        return None
    return _spearman(paired_factor, paired_return)


def _prices_by_index(
    price_lookup: Mapping[tuple[str, date], float],
) -> dict[str, dict[date, float]]:
    """把 (指数代码, 交易日) → 价格 拆成逐指数序列，只保留正价格。"""
    by_index: dict[str, dict[date, float]] = {}
    for (code, bar_date), price in price_lookup.items():
        if price > 0:
            by_index.setdefault(code, {})[bar_date] = price
    return by_index


def _window_returns(
    by_index: Mapping[str, Mapping[date, float]],
    entry_date: date,
    exit_date: date,
) -> dict[str, float]:
    """计算入场日到离场日的逐指数收益率（百分比），任一端缺价的指数剔除。"""
    returns: dict[str, float] = {}
    for code, series in by_index.items():
        entry = series.get(entry_date)
        exit_price = series.get(exit_date)
        if entry is None or exit_price is None:
            continue
        returns[code] = (exit_price / entry - 1) * 100
    return returns


def build_forward_returns(
    price_lookup: Mapping[tuple[str, date], float],
    trading_dates: Sequence[date],
    forward_days: int,
    entry_lag: int = 0,
) -> dict[date, dict[str, float]]:
    """按统一交易日历构建每个交易日的指数前瞻收益率（纯函数）。

    入场日为 ``trading_dates`` 中 T 之后第 ``entry_lag`` 个交易日（0 即 T 本身），
    离场日为入场日之后第 ``forward_days`` 个交易日。只有在入场日与离场日**当天**
    都有有效价格的指数才进入结果，缺行情的指数被剔除，不会顺延到更晚的 bar。

    Args:
        price_lookup: (指数代码, 交易日) → 价格。
        trading_dates: 升序交易日列表（观测到的日历）。
        forward_days: 前瞻交易日数量，需 ≥ 1。
        entry_lag: 入场延迟交易日数，需 ≥ 0。

    Returns:
        交易日 → {指数代码: 前瞻收益率}；日历长度不足以覆盖入场与前瞻窗口的
        日期不出现，窗口存在但没有指数合格时为空字典。
    """
    if forward_days < 1 or entry_lag < 0:
        return {}
    by_index = _prices_by_index(price_lookup)
    span = entry_lag + forward_days
    return {
        trade_date: _window_returns(
            by_index, trading_dates[index + entry_lag], trading_dates[index + span]
        )
        for index, trade_date in enumerate(trading_dates)
        if index + span < len(trading_dates)
    }


def build_holding_period_returns(
    price_lookup: Mapping[tuple[str, date], float],
    trading_dates: Sequence[date],
    decision_dates: Sequence[date],
    last_window_days: int,
) -> dict[date, dict[str, float]]:
    """按实际调仓持有期构建每个决策日的指数收益率（纯函数）。

    决策日 T_i 的持有期从 T_i 的下一交易日（成交日）开始，到下一个决策日
    T_{i+1} 的成交日结束；最后一个决策日没有后继，持有期取成交日之后第
    ``last_window_days`` 个交易日。相邻持有期首尾相接、互不重叠，因此观测可直接
    当作独立样本汇总，不需要再按前瞻期折算。

    Args:
        price_lookup: (指数代码, 交易日) → 成交价（按执行模型取开盘价或收盘价）。
        trading_dates: 升序交易日列表（观测到的日历）。
        decision_dates: 实际执行选股调仓的决策日（任意顺序）。
        last_window_days: 最后一个决策日的持有交易日数，需 ≥ 1。

    Returns:
        决策日 → {指数代码: 持有期收益率}；不在日历上、或日历不足以覆盖持有期的
        决策日不出现，持有期存在但没有指数合格时为空字典。
    """
    if last_window_days < 1:
        return {}
    position = {trade_date: index for index, trade_date in enumerate(trading_dates)}
    ordered = sorted(d for d in set(decision_dates) if d in position)
    by_index = _prices_by_index(price_lookup)
    result: dict[date, dict[str, float]] = {}
    successors: list[date | None] = [*ordered[1:], None]
    for current, following in zip(ordered, successors, strict=False):
        entry_index = position[current] + 1
        exit_index = (
            position[following] + 1 if following is not None else entry_index + last_window_days
        )
        if exit_index >= len(trading_dates):
            continue
        result[current] = _window_returns(
            by_index, trading_dates[entry_index], trading_dates[exit_index]
        )
    return result


def build_ic_observation(
    trade_date: date,
    factor_values: Mapping[str, float],
    forward_returns: Mapping[str, float],
    min_n: int,
) -> dict[str, Any]:
    """构造单个交易日的 IC 观测（纯函数）。

    Args:
        trade_date: 因子值对应的交易日。
        factor_values: 指数代码 → 因子值。
        forward_returns: 指数代码 → 前瞻收益率。
        min_n: 有效 IC 所需的最小配对样本数。

    Returns:
        含 ``trade_date`` / ``ic`` / ``cross_section_n`` / ``status`` 的字典；
        ``status`` 为 ``ok`` / ``low_n``；``cross_section_n`` 为配对后的实际样本数。
    """
    paired = sum(1 for code in factor_values if code in forward_returns)
    if paired < min_n:
        return {
            "trade_date": trade_date,
            "ic": None,
            "cross_section_n": paired,
            "status": STATUS_LOW_N,
        }
    ic = calc_rank_ic_from_values(factor_values, forward_returns, min_n)
    if ic is None:
        # 配对样本达标但相关未定义（常数横截面）
        return {
            "trade_date": trade_date,
            "ic": None,
            "cross_section_n": paired,
            "status": STATUS_LOW_N,
        }
    return {
        "trade_date": trade_date,
        "ic": ic,
        "cross_section_n": paired,
        "status": STATUS_OK,
    }


def summarize_ic(
    observations: Sequence[Mapping[str, Any]],
    forward_days: int,
    min_n: int = MIN_CROSS_SECTION_N,
    already_non_overlapping: bool = False,
) -> dict[str, Any]:
    """汇总 IC 观测序列（纯函数，IC 汇总统计的唯一实现）。

    只有 ``status == "ok"`` 的观测进入统计量；``low_n``（横截面不足）与
    ``no_forward``（缺少前瞻行情）分别计数并给出原因。

    Args:
        observations: ``build_ic_observation`` 产出的观测列表。
        forward_days: 前瞻交易日数量，用于折算 ``effective_n``。
        min_n: 有效 IC 所需的最小横截面指数数量（回显给调用方）。
        already_non_overlapping: 观测本身是否已按前瞻跨度间隔开。
            该参数必须由实际交易日历验证；不能仅因观测来自调仓日便置 True。
            未重叠窗口再按 ``forward_days`` 折算会二次折扣，存在任一重叠
            时则应保持 False 以避免高估统计显著性。

    Returns:
        含 ic_mean / ic_std / ic_ir / t_stat / ic_positive_ratio / count /
        effective_n / overlap / cross_section_n_* / excluded_low_n_days /
        dropped_no_forward_days / insufficient_reason 的字典。
    """
    ok = [item for item in observations if item.get("status") == STATUS_OK]
    low_n_days = sum(1 for item in observations if item.get("status") == STATUS_LOW_N)
    no_forward_days = sum(
        1 for item in observations if item.get("status") == STATUS_NO_FORWARD
    )
    max_n_seen = max(
        (
            int(item.get("cross_section_n") or 0)
            for item in observations
            if item.get("status") != STATUS_NO_FORWARD
        ),
        default=None,
    )
    cross_section_sizes = [int(item.get("cross_section_n") or 0) for item in ok]

    summary: dict[str, Any] = {
        "ic_mean": None,
        "ic_std": None,
        "ic_ir": None,
        "t_stat": None,
        "ic_positive_ratio": None,
        "count": 0,
        "effective_n": 0,
        "overlap": forward_days > 1 and not already_non_overlapping,
        "cross_section_n_avg": None,
        "cross_section_n_min": None,
        "cross_section_n_max": None,
        "cross_section_n_required": min_n,
        "excluded_low_n_days": low_n_days,
        "dropped_no_forward_days": no_forward_days,
        "insufficient_reason": None,
    }
    if not ok:
        summary["insufficient_reason"] = _insufficient_reason(
            observations, low_n_days, no_forward_days, max_n_seen, min_n
        )
        return summary

    ic_values = [float(item["ic"]) for item in ok]
    n = len(ic_values)
    mean = sum(ic_values) / n
    variance = sum((x - mean) ** 2 for x in ic_values) / (n - 1) if n > 1 else 0.0
    std = variance**0.5
    ic_ir = round(mean / std, 4) if std > 0 else None
    # 观测已按调仓周期间隔时不再折算；否则重叠窗口会让 ic_std 低估真实波动
    effective_n = n if already_non_overlapping or forward_days <= 1 else n // forward_days

    summary.update(
        {
            "ic_mean": round(mean, 4),
            "ic_std": round(std, 4),
            "ic_ir": ic_ir,
            "t_stat": round(ic_ir * math.sqrt(effective_n), 4) if ic_ir is not None else None,
            "ic_positive_ratio": round(sum(1 for x in ic_values if x > 0) / n, 4),
            "count": n,
            "effective_n": effective_n,
            "cross_section_n_avg": round(sum(cross_section_sizes) / n, 1),
            "cross_section_n_min": min(cross_section_sizes),
            "cross_section_n_max": max(cross_section_sizes),
        }
    )
    return summary


def _insufficient_reason(
    observations: Sequence[Mapping[str, Any]],
    low_n_days: int,
    no_forward_days: int,
    max_n_seen: int | None,
    min_n: int,
) -> str:
    """生成"未产出有效 IC"的可读原因。"""
    if not observations:
        return "区间内没有该因子的因子值，无法计算 Rank IC"
    parts: list[str] = []
    if low_n_days:
        parts.append(
            f"{low_n_days} 个交易日横截面不足 {min_n} 个指数"
            + (f"（最多 {max_n_seen} 个）" if max_n_seen else "")
        )
    if no_forward_days:
        parts.append(f"{no_forward_days} 个交易日缺少前瞻行情")
    if not parts:
        return "区间内没有可用于计算 Rank IC 的观测"
    return "；".join(parts) + "，未产出有效 Rank IC"


def _load_ic_observations(
    db: Session,
    instance: FactorInstance,
    start_date: date,
    end_date: date,
    forward_days: int,
    min_n: int,
    registry: FactorTemplateRegistry | None = None,
) -> list[dict[str, Any]]:
    """批量加载并构造区间内的 IC 观测。

    横截面取该区间起点的 point-in-time 指数集合，因子值由现算服务一次算出，
    不做逐日往返查询；前瞻收益统一从指数日线收盘价构造，入场延迟
    ``IC_ENTRY_LAG_DAYS`` 个交易日（T+1 收盘入场）。

    Args:
        db: SQLAlchemy 同步 Session。
        instance: 已解析的因子实例。
        start_date: 起始日期（含）。
        end_date: 截止日期（含）。
        forward_days: 前瞻交易日数量。
        min_n: 有效 IC 所需的最小横截面指数数量。
        registry: 因子模板注册表，None 时使用进程级单例。

    Returns:
        按交易日升序的观测列表（含 low_n / no_forward 观测）。
    """
    bar_repo = IndexDailyBarRepository(db)
    window_end = end_date + timedelta(days=FORWARD_LOOKAHEAD_CALENDAR_DAYS)
    # 日历取全部指数的观测并集：不因某个指数缺行情而丢失交易日
    trading_dates = bar_repo.find_all_trading_dates(start_date, window_end)
    if not trading_dates:
        return []
    observation_dates = [trade_date for trade_date in trading_dates if trade_date <= end_date]

    index_codes = [
        row.index_code
        for row in BenchmarkIndexRepository(db).find_for_period(start_date)
    ]
    bar_map = bar_repo.find_all_date_range(start_date, window_end, index_codes)
    price_lookup: dict[tuple[str, date], float] = {}
    for (code, bar_date), row in bar_map.items():
        if row.close_price is not None:
            price_lookup[(code, bar_date)] = float(row.close_price)

    forward_returns = build_forward_returns(
        price_lookup, trading_dates, forward_days, entry_lag=IC_ENTRY_LAG_DAYS
    )

    matrix = FactorMatrix()
    if observation_dates and index_codes:
        compute = FactorComputeService(db, registry or get_factor_template_registry())
        matrix = compute.compute_matrix([instance], index_codes, observation_dates)

    observations: list[dict[str, Any]] = []
    for trade_date in observation_dates:
        per_index = forward_returns.get(trade_date)
        if per_index is None:
            observations.append(
                {
                    "trade_date": trade_date,
                    "ic": None,
                    "cross_section_n": 0,
                    "status": STATUS_NO_FORWARD,
                }
            )
            continue
        day = matrix.day(trade_date)
        values = {
            code: value
            for (code, ref), value in day.items()
            if ref == instance.instance_id and value is not None
        }
        observations.append(
            build_ic_observation(trade_date, values, per_index, min_n)
        )
    return observations


def analyze_ic(
    db: Session,
    instance: FactorInstance,
    start_date: date,
    end_date: date,
    forward_days: int = 1,
    min_n: int = MIN_CROSS_SECTION_N,
    registry: FactorTemplateRegistry | None = None,
) -> dict[str, Any]:
    """一次加载同时产出 IC 序列与汇总统计（推荐入口）。

    Args:
        db: SQLAlchemy 同步 Session。
        instance: 已解析的因子实例。
        start_date: 起始日期（含）。
        end_date: 截止日期（含）。
        forward_days: 前瞻交易日数量，需 ≥ 1。
        min_n: 有效 IC 所需的最小横截面指数数量。
        registry: 因子模板注册表，None 时使用进程级单例。

    Returns:
        ``{"series": [...], "summary": {...}}``；``series`` 每项含
        trade_date / ic / cross_section_n，按日期升序且只含有效观测；
        ``summary.entry_lag_days`` 记录收益窗口的入场延迟。
    """
    if start_date > end_date or forward_days < 1:
        summary = summarize_ic([], forward_days, min_n)
        summary["entry_lag_days"] = IC_ENTRY_LAG_DAYS
        return {"series": [], "summary": summary}
    observations = _load_ic_observations(
        db, instance, start_date, end_date, forward_days, min_n, registry
    )
    summary = summarize_ic(observations, forward_days, min_n)
    summary["entry_lag_days"] = IC_ENTRY_LAG_DAYS
    series = [
        {
            "trade_date": str(item["trade_date"]),
            "ic": float(item["ic"]),
            "cross_section_n": int(item["cross_section_n"]),
        }
        for item in observations
        if item.get("status") == STATUS_OK
    ]
    return {"series": series, "summary": summary}


def analyze_backtest_score_ic(
    db: Session,
    backtest_id: str,
    start_date: date,
    end_date: date,
    forward_days: int = 1,
    min_n: int = MIN_SCORE_CROSS_SECTION_N,
) -> dict[str, Any]:
    """计算已落库策略综合分数的 Rank IC。

    综合分数仅取**实际执行选股调仓日**中真正参与评分的资产（``scored=True``），
    收益统一从指数日线构造，避免 ``backtest_index_result.index_return`` 只记录
    入选资产而造成的横截面选择偏差。

    收益窗口与策略实际持有期一致：决策日 T 的下一交易日按回测执行模型成交
    （``t_plus_1_open`` 取开盘价、``t_plus_1_close`` 取收盘价），持有到下一个
    选股调仓日的成交日；区间内最后一个调仓日持有 ``forward_days`` 个交易日。
    相邻窗口首尾相接、互不重叠，汇总时 ``effective_n`` 等于观测数，衰减检验也
    不再抽样。

    ``scored=False`` 的行必须排除：那些行的 ``signal_score`` 是占位 0.0（未被
    评分，或被候选池/过滤规则拒绝），把它们留在横截面里会占据固定底部名次，
    既扭曲 IC 均值，也压缩日间波动、虚高 t 值。

    横截面门槛默认取 ``MIN_SCORE_CROSS_SECTION_N``（5）而不是单因子口径的 20：
    这里的横截面是"当日评分集合"，其规模由策略的标的范围与过滤设计决定，
    沿用 20 会让窄池策略永久拿不到任何 IC 证据。

    Args:
        db: SQLAlchemy 同步 Session。
        backtest_id: 回测标识（须由迁移 0053 之后写入，否则缺少 scored 标记）。
        start_date: 监控区间起始日（含）。
        end_date: 监控区间截止日（含）。
        forward_days: 选股调仓周期对应的交易日数，只用于最后一个调仓日的持有期。
        min_n: 有效 IC 所需的最小**评分资产**数量。

    Returns:
        ``{"series": [...], "summary": {...}}``；``summary`` 在
        :func:`summarize_ic` 基础上追加 ``execution_model`` / ``scored_n_avg`` /
        ``universe_n_avg`` / ``coverage_ratio`` / ``unscored_rows`` 诊断项。
    """
    if start_date > end_date or forward_days < 1:
        return {
            "series": [],
            "summary": _score_ic_summary(
                [], forward_days, min_n, None, None, 0, DEFAULT_EXECUTION_MODEL
            ),
        }

    repo = BacktestRepository(db)
    run = repo.find_by_id(backtest_id)
    # 存量回测缺执行模型时按系统缺省解释，与回测服务一致
    execution_model = str(
        ((run.params or {}) if run is not None else {}).get(
            "_execution_model", DEFAULT_EXECUTION_MODEL
        )
    )
    rows = repo.find_index_results(backtest_id, start_date=start_date, end_date=end_date)
    # 迁移前历史行没有此标记，按 True 兼容；新生命周期监控回测会精确记录。
    selection_dates = {
        row.trade_date for row in rows if getattr(row, "selection_rebalanced", True)
    }
    scores_by_date: dict[date, dict[str, float]] = {}
    universe_counts: dict[date, int] = {}
    index_codes: set[str] = set()
    unscored_rows = 0
    for row in rows:
        trade_date = row.trade_date
        if trade_date not in selection_dates:
            continue
        universe_counts[trade_date] = universe_counts.get(trade_date, 0) + 1
        # 缺少 scored 字段的存量记录按"已评分"处理
        if getattr(row, "scored", True) is False:
            unscored_rows += 1
            continue
        score = float(row.signal_score)
        if not math.isfinite(score):
            unscored_rows += 1
            continue
        scores_by_date.setdefault(trade_date, {})[row.index_code] = score
        index_codes.add(row.index_code)

    def summary_of(observations: list[dict[str, Any]]) -> dict[str, Any]:
        """按本函数的覆盖度口径汇总观测。"""
        return _score_ic_summary(
            observations,
            forward_days,
            min_n,
            scores_by_date,
            universe_counts,
            unscored_rows,
            execution_model,
        )

    if not universe_counts:
        return {"series": [], "summary": summary_of([])}

    # 每个实际选股调仓日都产出观测（即使当天一个资产都没被评分），这样
    # "横截面不足"会以 excluded_low_n_days 的形式显式计数，而不是静默消失；
    # 这些日期同时是前一个持有期的终点。
    observation_dates = sorted(universe_counts)
    window_end = end_date + timedelta(days=FORWARD_LOOKAHEAD_CALENDAR_DAYS)
    bar_repo = IndexDailyBarRepository(db)
    trading_dates = bar_repo.find_all_trading_dates(start_date, window_end)
    holding_returns: dict[date, dict[str, float]] = {}
    if trading_dates:
        bar_map = bar_repo.find_all_date_range(start_date, window_end, sorted(index_codes))
        use_open = execution_model == EXECUTION_MODEL_OPEN
        price_lookup: dict[tuple[str, date], float] = {}
        for key, bar in bar_map.items():
            price = bar.open_price if use_open else bar.close_price
            if price is not None:
                price_lookup[key] = float(price)
        holding_returns = build_holding_period_returns(
            price_lookup, trading_dates, observation_dates, forward_days
        )

    observations: list[dict[str, Any]] = []
    for trade_date in observation_dates:
        per_index = holding_returns.get(trade_date)
        if per_index is None:
            observations.append(
                {
                    "trade_date": trade_date,
                    "ic": None,
                    "cross_section_n": 0,
                    "status": STATUS_NO_FORWARD,
                }
            )
            continue
        observations.append(
            build_ic_observation(
                trade_date, scores_by_date.get(trade_date, {}), per_index, min_n
            )
        )

    summary = summary_of(observations)
    series = [
        {
            "trade_date": str(item["trade_date"]),
            "ic": float(item["ic"]),
            "cross_section_n": int(item["cross_section_n"]),
        }
        for item in observations
        if item.get("status") == STATUS_OK
    ]
    return {"series": series, "summary": summary}


def _score_ic_summary(
    observations: Sequence[Mapping[str, Any]],
    forward_days: int,
    min_n: int,
    scored_by_date: Mapping[date, Mapping[str, float]] | None,
    universe_counts: Mapping[date, int] | None,
    unscored_rows: int,
    execution_model: str,
) -> dict[str, Any]:
    """在 :func:`summarize_ic` 之上补充组合分数 IC 的覆盖度诊断。

    组合分数 IC 的收益窗口是首尾相接的实际持有期，观测之间不重叠，
    因此按 ``already_non_overlapping=True`` 汇总。

    ``coverage_ratio`` 按整段区间的总量计算（而不是逐日比例的均值），
    避免评分资产极少的日子把小分母比例放大成误导性的高覆盖。

    Args:
        observations: IC 观测列表（仅选股调仓日）。
        forward_days: 选股调仓周期对应的交易日数（回显给调用方）。
        min_n: 横截面门槛。
        scored_by_date: 每日真正参与评分的资产映射，None 表示无数据。
        universe_counts: 每日落库标的数，None 表示无数据。
        unscored_rows: 未参与评分的行数（含得分非有限的行）。
        execution_model: 收益窗口取价所依据的回测执行模型。

    Returns:
        汇总字典。
    """
    summary = summarize_ic(observations, forward_days, min_n, already_non_overlapping=True)
    summary["execution_model"] = execution_model
    scored = scored_by_date or {}
    universe = universe_counts or {}
    scored_total = sum(len(m) for m in scored.values())
    universe_total = sum(universe.values())
    summary["scored_n_avg"] = round(scored_total / len(scored), 1) if scored else None
    summary["universe_n_avg"] = (
        round(universe_total / len(universe), 1) if universe else None
    )
    summary["coverage_ratio"] = (
        round(scored_total / universe_total, 4) if universe_total else None
    )
    summary["unscored_rows"] = unscored_rows
    return summary


def calc_factor_correlation_matrix(
    db: Session,
    trade_date: date,
    factor_ids: list[str] | None = None,
    min_n: int = MIN_CROSS_SECTION_N,
    registry: FactorTemplateRegistry | None = None,
) -> dict[str, Any]:
    """计算因子间截面 Rank 相关矩阵。

    对指定日期的全部活跃指数，按**成对交集**计算各因子值之间的 Spearman
    相关系数；因子值由现算服务按各模板默认参数一次算出。

    Args:
        db: SQLAlchemy 同步 Session。
        trade_date: 交易日。
        factor_ids: 要计算的模板 ID 列表，None 表示全部已注册模板。
        min_n: 计算相关系数所需的最小成对样本数。
        registry: 因子模板注册表，None 时使用进程级单例。

    Returns:
        含 factor_ids / matrix / pair_counts / index_count /
        undetermined_pair_count / trade_date 的字典；``index_count`` 为当日
        有任一因子值的指数数量（原始横截面规模）。
    """
    templates = registry or get_factor_template_registry()
    refs = list(factor_ids) if factor_ids else templates.ids()
    instances = [templates.resolve(ref) for ref in refs]
    index_codes = [
        row.index_code for row in BenchmarkIndexRepository(db).find_for_period(trade_date)
    ]

    values_by_factor: dict[str, dict[str, float]] = {}
    index_codes_with_value: set[str] = set()
    if instances and index_codes:
        matrix = FactorComputeService(db, templates).compute_matrix(
            instances, index_codes, [trade_date]
        )
        day = matrix.day(trade_date)
        for instance in instances:
            code_values = {
                code: value
                for (code, ref), value in day.items()
                if ref == instance.instance_id and value is not None
            }
            if code_values:
                values_by_factor[instance.instance_id] = code_values
                index_codes_with_value.update(code_values)

    if len(values_by_factor) < 2:
        return {
            "factor_ids": sorted(values_by_factor),
            "matrix": [],
            "pair_counts": [],
            "index_count": len(index_codes_with_value),
            "undetermined_pair_count": 0,
            "trade_date": str(trade_date),
        }

    factor_id_list, matrix, pair_counts, undetermined = pairwise_rank_correlation(
        values_by_factor, min_n
    )
    return {
        "factor_ids": factor_id_list,
        "matrix": matrix,
        "pair_counts": pair_counts,
        "index_count": len(index_codes_with_value),
        "undetermined_pair_count": undetermined,
        "trade_date": str(trade_date),
    }
def pairwise_rank_correlation(
    values_by_factor: Mapping[str, Mapping[str, float]],
    min_n: int = MIN_CROSS_SECTION_N,
) -> tuple[list[str], list[list[float | None]], list[list[int]], int]:
    """计算因子两两之间的截面 Rank 相关系数（纯函数）。

    每一对因子使用**该对自身**的交集指数（而不是"所有因子都有值"的全局交集），
    否则因子覆盖不一致时交集会塌缩到少数指数甚至为空。

    Args:
        values_by_factor: 因子标识 → {指数代码: 因子值}。
        min_n: 计算相关系数所需的最小成对样本数。

    Returns:
        (factor_ids, matrix, pair_counts, undetermined_pair_count)；
        ``matrix[i][j]`` 在样本不足或相关未定义时为 None（不伪造为 0），
        对角线恒为 1.0；``pair_counts[i][j]`` 为该对的实际交集指数数量。
    """
    factor_ids = sorted(values_by_factor)
    size = len(factor_ids)
    matrix: list[list[float | None]] = [[None] * size for _ in range(size)]
    pair_counts: list[list[int]] = [[0] * size for _ in range(size)]
    undetermined = 0
    for i in range(size):
        left = values_by_factor[factor_ids[i]]
        matrix[i][i] = 1.0
        pair_counts[i][i] = len(left)
        for j in range(i + 1, size):
            right = values_by_factor[factor_ids[j]]
            common = [code for code in left if code in right]
            pair_counts[i][j] = pair_counts[j][i] = len(common)
            corr = None
            if len(common) >= min_n:
                corr = _spearman(
                    [left[code] for code in common], [right[code] for code in common]
                )
            matrix[i][j] = matrix[j][i] = corr
            if corr is None:
                undetermined += 1
    return factor_ids, matrix, pair_counts, undetermined
