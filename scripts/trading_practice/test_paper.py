"""模拟盘引擎 `paper.py` 的撮合与记账测试（纯函数，不连数据库）。

运行（仓库根目录）::

    apps/api/.venv/Scripts/python.exe -m pytest scripts/trading_practice/test_paper.py
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import paper
import pytest
from paper import CN_TZ

START = "2026-12-09"  # 周三，开户时最新已同步交易日


def at(s: str) -> datetime:
    """北京时间时刻。"""
    return datetime.fromisoformat(s).replace(tzinfo=CN_TZ)


def mk_state(
    cash: float = 100_000.0,
    commission: float = 0.0,
    min_fee: float = 0.0,
    slippage: float = 0.0,
    codes: tuple[str, ...] = ("A",),
) -> dict[str, Any]:
    """零成本、比例为 1 的测试账户。"""
    etfs = {c: paper.make_etf(f"{c}基金", f"I{c}", 0.0, 0.0, 1.0, START) for c in codes}
    cfg = {"commission": commission, "min_fee": min_fee, "slippage": slippage, "bench": "B"}
    return paper.new_state(cash, cfg, etfs, START, 1000.0, at(f"{START} 20:00"))


def bar(d: str, o: float, h: float, lo: float, c: float) -> list[Any]:
    """一根代理价 K 线。"""
    return [d, o, h, lo, c, 1.0]


def settle(
    state: dict[str, Any], bars: dict[str, list[list[Any]]], now: str = "2026-12-31 20:00"
) -> tuple[list[str], str | None]:
    """以所有 K 线日期为交易日结算。"""
    dates = sorted({r[0] for rows in bars.values() for r in rows})
    bench = {d: 1000.0 for d in dates}
    return paper.settle_bars(state, bars, bench, at(now))


def buy(state: dict[str, Any], now: str, **kw: Any) -> dict[str, Any]:
    """下一笔买单（缺省按金额、开盘价）。"""
    spec = {"code": "A", "side": "buy", "mode": "amount", "value": 10_000.0, "kind": "open"}
    spec.update(kw)
    return paper.place_order(state, at(now), **spec)


# ---------------------------------------------------------------- 生效时刻
@pytest.mark.parametrize(
    ("now", "kind", "eff"),
    [
        ("2026-12-10 08:00", "open", "2026-12-10"),
        ("2026-12-10 09:31", "open", "2026-12-11"),
        ("2026-12-10 09:31", "limit", "2026-12-11"),
        ("2026-12-10 14:59", "close", "2026-12-10"),
        ("2026-12-10 15:01", "close", "2026-12-11"),
        ("2026-12-12 10:00", "open", "2026-12-13"),
    ],
)
def test_eff_date(now: str, kind: str, eff: str) -> None:
    """开盘类委托以 09:30 为界，尾盘单以 15:00 为界。"""
    assert paper.eff_date(at(now), kind) == eff


def test_order_after_cutoff_hits_next_bar() -> None:
    """09:31 下的开盘价单不作用于当天，作用于下一根 K 线。"""
    st = mk_state()
    buy(st, "2026-12-10 09:31")
    settle(
        st, {"A": [bar("2026-12-10", 1.0, 1.0, 1.0, 1.0), bar("2026-12-11", 2.0, 2.0, 2.0, 2.0)]}
    )
    assert st["trades"][0]["date"] == "2026-12-11"
    assert st["trades"][0]["price"] == 2.0


def test_weekend_order_hits_monday() -> None:
    """周六下的单作用于下周一的 K 线。"""
    st = mk_state()
    st["last_settled"] = "2026-12-11"
    buy(st, "2026-12-12 10:00")
    settle(st, {"A": [bar("2026-12-14", 1.0, 1.0, 1.0, 1.0)]})
    assert st["trades"][0]["date"] == "2026-12-14"


def test_eff_never_before_settled_day() -> None:
    """当天 K 线已结算时，15:00 前的尾盘单也顺延到下一交易日。"""
    st = mk_state()
    st["last_settled"] = "2026-12-10"
    o = buy(st, "2026-12-10 14:00", kind="close")
    assert o["eff"] == "2026-12-11"


# ---------------------------------------------------------------- 成交价与数量
def test_open_fill_with_slippage_lots_and_min_fee() -> None:
    """开盘价计滑点并取 0.001 元，数量向下取整到手，佣金不足最低按最低收。"""
    st = mk_state(commission=0.00025, min_fee=5.0, slippage=0.0005)
    buy(st, "2026-12-10 08:00", value=10_000.0)
    settle(st, {"A": [bar("2026-12-10", 4.0, 4.1, 3.9, 4.05)]})
    t = st["trades"][0]
    assert t["price"] == 4.002
    assert t["shares"] == 2400
    assert t["fee"] == 5.0
    assert st["cash"] == pytest.approx(100_000 - 2400 * 4.002 - 5.0)


def test_limit_buy_gap_and_expiry() -> None:
    """限价买入跳空低开按开盘成交且不计滑点；未触及时当日有效单到期失效。"""
    st = mk_state(slippage=0.001)
    o1 = buy(st, "2026-12-10 08:00", kind="limit", price=3.9)
    o2 = buy(st, "2026-12-10 08:00", kind="limit", price=3.0)
    settle(st, {"A": [bar("2026-12-10", 3.85, 4.0, 3.8, 3.95)]})
    assert o1["status"] == "filled" and o1["fill"]["price"] == 3.85
    assert o2["status"] == "expired"


def test_stop_buy_gap_up() -> None:
    """突破买入跳空高开时按开盘价成交。"""
    st = mk_state()
    o = buy(st, "2026-12-10 08:00", kind="stop", price=4.1)
    settle(st, {"A": [bar("2026-12-10", 4.2, 4.3, 4.15, 4.25)]})
    assert o["fill"]["price"] == 4.2


def test_cash_shortage_shrinks_then_rejects() -> None:
    """现金不足时缩减到买得起的手数；一手都买不起时拒单。"""
    st = mk_state(cash=10_000.0)
    o1 = buy(st, "2026-12-10 08:00", mode="shares", value=5000)
    settle(st, {"A": [bar("2026-12-10", 4.0, 4.0, 4.0, 4.0)]})
    assert o1["fill"]["shares"] == 2500
    o2 = buy(st, "2026-12-10 20:00", mode="shares", value=100)
    settle(st, {"A": [bar("2026-12-11", 4.0, 4.0, 4.0, 4.0)]})
    assert o2["status"] == "rejected"


# ---------------------------------------------------------------- T+1 与止损止盈
def test_t_plus_one_and_attached_stop() -> None:
    """当日买入不能卖，随单止损次日才生效；次日跳空低开按开盘价止损。"""
    st = mk_state()
    buy(st, "2026-12-10 08:00", value=40_000.0, stop=3.5)
    sell = paper.place_order(
        st, at("2026-12-10 10:00"), code="A", side="sell", mode="all", value=None, kind="close"
    )
    sell["eff"] = "2026-12-10"  # 模拟同日尾盘卖出
    settle(
        st,
        {
            "A": [
                bar("2026-12-10", 4.0, 4.0, 3.4, 3.6),
                bar("2026-12-11", 3.45, 3.6, 3.3, 3.5),
            ]
        },
    )
    assert sell["status"] == "rejected" and "T+1" in sell["reason"]
    stop_trade = st["trades"][-1]
    assert stop_trade["date"] == "2026-12-11"
    assert stop_trade["reason"] == "止损" and stop_trade["price"] == 3.45
    assert "A" not in st["positions"]


def test_protect_takes_effect_by_cutoff_and_cancels_close_orders() -> None:
    """09:30 后设置的止盈从下一交易日生效；触发当天该 ETF 的尾盘单取消。"""
    st = mk_state()
    buy(st, "2026-12-10 08:00", value=40_000.0)
    settle(st, {"A": [bar("2026-12-10", 4.0, 4.0, 4.0, 4.0)]})
    paper.set_protect(st, "A", "keep", 4.2, at("2026-12-11 10:00"))
    o = buy(st, "2026-12-12 08:00", kind="close", value=4_000.0)
    settle(
        st,
        {
            "A": [
                bar("2026-12-10", 4.0, 4.0, 4.0, 4.0),
                bar("2026-12-11", 4.1, 4.3, 4.0, 4.1),
                bar("2026-12-14", 4.1, 4.25, 4.0, 4.1),
            ]
        },
    )
    tp = [t for t in st["trades"] if t["reason"] == "止盈"]
    assert len(tp) == 1 and tp[0]["date"] == "2026-12-14" and tp[0]["price"] == 4.2
    assert o["status"] == "cancelled"


def test_close_condition_not_met() -> None:
    """尾盘条件单收盘不满足时取消。"""
    st = mk_state()
    o = buy(st, "2026-12-10 14:00", kind="close", if_above=4.1)
    settle(st, {"A": [bar("2026-12-10", 4.0, 4.2, 3.9, 4.05)]})
    assert o["status"] == "cancelled" and not st["trades"]


# ---------------------------------------------------------------- 撤单
def test_cancel_before_and_after_effect() -> None:
    """生效前撤单立即撤销；生效后撤单从下一根 K 线起撤销，当天照常撮合。"""
    st = mk_state()
    o1 = buy(st, "2026-12-10 08:00")
    assert "已撤销" in paper.cancel_order(st, o1["id"], at("2026-12-10 09:00"))
    assert o1["status"] == "cancelled"
    o2 = buy(st, "2026-12-10 08:00", kind="limit", price=3.9, valid=5)
    paper.cancel_order(st, o2["id"], at("2026-12-10 10:00"))
    assert o2["cancel_eff"] == "2026-12-11"
    settle(st, {"A": [bar("2026-12-10", 4.0, 4.0, 3.8, 3.9)]})
    assert o2["status"] == "filled"
    o3 = buy(st, "2026-12-10 20:00", kind="limit", price=3.0, valid=5)
    paper.cancel_order(st, o3["id"], at("2026-12-11 10:00"))
    settle(
        st, {"A": [bar("2026-12-11", 3.5, 3.5, 3.5, 3.5), bar("2026-12-14", 3.0, 3.0, 2.9, 3.0)]}
    )
    assert o3["status"] == "cancelled"


# ---------------------------------------------------------------- 代理价、定投、再平衡、资金进出
def test_proxy_factor_drift() -> None:
    """费率与股息按自然日复利漂移，比例相乘。"""
    etf = paper.make_etf("x", "I", 0.5, 2.0, 0.001, "2025-12-09")
    assert paper.proxy_factor(etf, "2026-12-09") == pytest.approx(0.001 * 1.015)
    assert paper.proxy_factor(etf, "2025-12-09") == pytest.approx(0.001)


def test_dca_weekly_and_monthly() -> None:
    """每周第一根 K 线、每月指定日起第一根 K 线各生成一笔尾盘买单。"""
    st = mk_state(cash=1_000_000.0)
    paper.add_dca(st, at("2026-12-09 20:00"), "A", 1000.0, "week", 1)
    paper.add_dca(st, at("2026-12-09 20:00"), "A", 5000.0, "month", 12)
    days = ["2026-12-10", "2026-12-11", "2026-12-14", "2026-12-15", "2026-12-21", "2027-01-04"]
    settle(st, {"A": [bar(d, 1.0, 1.0, 1.0, 1.0) for d in days]}, now="2027-01-10 20:00")
    dca = [(t["date"], t["amount"]) for t in st["trades"]]
    assert dca == [
        ("2026-12-10", 1000.0),
        ("2026-12-14", 1000.0),
        ("2026-12-14", 5000.0),
        ("2026-12-21", 1000.0),
        ("2027-01-04", 1000.0),
    ]


def test_rebalance_targets() -> None:
    """再平衡按目标权重生成委托，未列出的持仓清仓，先卖后买。"""
    st = mk_state(codes=("A", "B", "C"))
    st["positions"]["C"] = {
        "shares": 20_000, "cost": 20_000.0, "open_date": START,
        "stop": None, "tp": None, "pending": None,
    }  # fmt: skip
    st["cash"] = 80_000.0
    paper.plan_rebalance(st, at("2026-12-10 14:00"), {"A": 0.5, "B": 0.3}, "close", None)
    rows = [bar("2026-12-10", 1.0, 1.0, 1.0, 1.0)]
    settle(st, {"A": rows, "B": rows, "C": rows})
    assert st["positions"]["A"]["shares"] == 50_000
    assert st["positions"]["B"]["shares"] == 30_000
    assert "C" not in st["positions"]
    assert st["cash"] == pytest.approx(20_000.0)


def test_twr_unaffected_by_deposit() -> None:
    """入金按单位净值增加份额，时间加权收益不受资金进出影响。"""
    st = mk_state()
    buy(st, "2026-12-10 08:00", value=100_000.0)
    settle(st, {"A": [bar("2026-12-10", 1.0, 1.1, 1.0, 1.1)]})
    assert st["nav"][-1]["unit_nav"] == pytest.approx(1.1)
    paper.cash_flow(st, 110_000.0, at("2026-12-10 20:00"))
    settle(st, {"A": [bar("2026-12-11", 1.1, 1.1, 1.1, 1.1)]})
    assert st["nav"][-1]["equity"] == pytest.approx(220_000.0)
    assert st["nav"][-1]["unit_nav"] == pytest.approx(1.1)


def test_settle_waits_for_missing_bar() -> None:
    """相关 ETF 缺当日 K 线时结算停在前一天并给出说明。"""
    st = mk_state(codes=("A", "B"))
    buy(st, "2026-12-10 08:00", code="B")
    _, waiting = settle(
        st,
        {
            "A": [bar("2026-12-10", 1.0, 1.0, 1.0, 1.0), bar("2026-12-11", 1.0, 1.0, 1.0, 1.0)],
            "B": [bar("2026-12-10", 1.0, 1.0, 1.0, 1.0)],
        },
    )
    assert st["last_settled"] == "2026-12-10"
    assert waiting and "IB" in waiting


def test_report_basic() -> None:
    """周报含区间收益、成交与免责声明。"""
    st = mk_state()
    buy(st, "2026-12-10 08:00", value=50_000.0, view="long", conf=3, note="测试")
    settle(
        st, {"A": [bar("2026-12-10", 1.0, 1.0, 1.0, 1.0), bar("2026-12-11", 1.0, 1.1, 1.0, 1.1)]}
    )
    key, md = paper.build_report(st, "week", None)
    assert key == "2026-W50"
    assert "+5.00%" in md and "A基金" in md and "不构成投资建议" in md
