"""行业成分事件解析与去重统计纯函数（不依赖数据库）。"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date
from typing import Any


def resolve_classification_events(
    rows: Iterable[tuple[str, date, str]],
    *,
    prefix_to_l1: Mapping[str, str],
    epoch: date,
) -> tuple[list[tuple[str, str, date]], int]:
    """把申万分类历史行解析为一级行业成分事件。

    申万 2021 版改版只为分类变化的股票新增行，分类未变的股票保留旧行，
    其 6 位代码在现行体系下仍有效；因此不按更新日期筛选，而按每只股票的
    时间线处理：
    - 只保留最后一条无法映射的旧编码行之后、可按前两位映射的行，避免旧编码
      段被丢弃后更早的行业被错误延续；
    - 计入日期早于分类体系切换日的行统一从切换日生效；
    - 同一股票同一生效日只保留时间线上最后一行。

    Args:
        rows: (股票代码, 计入日期, 6 位分类代码) 序列，同一股票内按出现顺序
            作为同日先后。
        prefix_to_l1: 分类代码前两位 → 一级行业代码。
        epoch: 分类体系切换日。

    Returns:
        ``((股票代码, 一级行业代码, 生效日) 列表, 未采纳的行数)``，按股票、生效日升序。
    """
    by_stock: dict[str, list[tuple[date, int, str]]] = {}
    total = 0
    for order, (stock_code, start_date, classification_code) in enumerate(rows):
        total += 1
        by_stock.setdefault(stock_code, []).append((start_date, order, classification_code))
    events: list[tuple[str, str, date]] = []
    for stock_code in sorted(by_stock):
        timeline = sorted(by_stock[stock_code])
        mapped = [prefix_to_l1.get(code[:2]) for _, _, code in timeline]
        unmapped_positions = [i for i, industry in enumerate(mapped) if industry is None]
        first_usable = unmapped_positions[-1] + 1 if unmapped_positions else 0
        by_start: dict[date, str] = {}
        for (start_date, _, _), industry in zip(timeline[first_usable:], mapped[first_usable:]):
            if industry is not None:
                by_start[max(start_date, epoch)] = industry
        events.extend(
            (stock_code, industry, start_date) for start_date, industry in sorted(by_start.items())
        )
    return events, total - len(events)


def current_membership_counts(
    events: Iterable[tuple[str, str, date]],
    *,
    end_date: date,
) -> dict[str, int]:
    """统计 end_date 时各一级行业的有效成分股数量。

    每只股票取 start_date 不晚于 end_date 的最新成分事件，再按一级行业汇总
    去重后的数量（与扩散重建当日有效成分的口径一致）。

    Args:
        events: (stock_code, industry_code, start_date) 三元组序列。
        end_date: 成分归属生效截止日（含）。

    Returns:
        行业代码 → 成分股数量字典；无有效成分时为空字典。
    """
    counts: dict[str, int] = {}
    for industry_code in current_membership_map(events, end_date=end_date).values():
        counts[industry_code] = counts.get(industry_code, 0) + 1
    return counts


def current_membership_map(
    events: Iterable[tuple[str, str, date]],
    *,
    end_date: date,
) -> dict[str, str]:
    """返回 end_date 时每只股票所属的一级行业。

    每只股票取 start_date 不晚于 end_date 的最新成分事件。

    Args:
        events: (stock_code, industry_code, start_date) 三元组序列。
        end_date: 成分归属生效截止日（含）。

    Returns:
        股票代码 → 行业代码字典。
    """
    best: dict[str, tuple[date, str]] = {}
    for stock_code, industry_code, start_date in events:
        if start_date > end_date:
            continue
        current = best.get(stock_code)
        if current is None or start_date > current[0]:
            best[stock_code] = (start_date, industry_code)
    return {stock_code: industry_code for stock_code, (_, industry_code) in best.items()}


def normalize_event_rows(
    rows: Iterable[Any],
) -> list[tuple[str, str, date]]:
    """把仓库查询行规范为 (stock_code, industry_code, start_date) 三元组。

    Args:
        rows: 含 stock_code/industry_code/start_date 属性的模型行或
            同序元组/行结果。

    Returns:
        三元组列表。
    """
    result: list[tuple[str, str, date]] = []
    for row in rows:
        if hasattr(row, "stock_code"):
            result.append((row.stock_code, row.industry_code, row.start_date))
        else:
            result.append((str(row[0]), str(row[1]), row[2]))
    return result
