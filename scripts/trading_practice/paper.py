"""场内 ETF 前向模拟盘引擎（模拟盘技能的配套脚本）。

按真实日期向前模拟场内 ETF 账户：用户在开盘前下开盘价单、限价单、触发单和止损止盈，盘中不
操作，尾盘单按当日收盘价成交。系统没有 ETF 行情，ETF 价格由跟踪指数的日线代理：

    代理价 = 指数点位 × 比例 × (1 + (股息率 − 费率) / 100) ^ (自登记日起的自然日 / 365)

指数日线每天收盘后同步入库；每个命令先结算上次结算日之后已同步的交易日。委托的生效日按
下单时的北京时间判定（开盘价、限价、触发单和止损止盈以 09:30 为界，尾盘单以 15:00 为界），
不能补录或倒填。只读 `index_daily_bar` / `benchmark_index`，不写任何业务表，不属于平台功能。

账户数据写在仓库 `tmp/paper-trading/account/`（已被 git 忽略）；环境变量
`PAPER_TRADING_ROOT` 可指定其他目录。

用法（仓库根目录，使用 apps/api 虚拟环境的 Python）::

    apps/api/.venv/Scripts/python.exe scripts/trading_practice/paper.py <命令> [参数]
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import sys
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import psycopg

from practice import (
    REPO,
    DayLabel,
    db,
    features,
    index_names,
    levels_report,
    load_bars,
    trend_volume_lines,
)

ROOT = Path(os.environ.get("PAPER_TRADING_ROOT") or REPO / "tmp" / "paper-trading")
ACC = ROOT / "account"
STATE = ACC / "state.json"

CN_TZ = timezone(timedelta(hours=8))
OPEN_CUTOFF = time(9, 30)
CLOSE_CUTOFF = time(15, 0)
LOT = 100
KINDS = ("open", "limit", "stop", "close")
KIND_CN = {"open": "开盘价", "limit": "限价", "stop": "触发", "close": "尾盘收盘价"}
STATUS_CN = {
    "open": "待成交",
    "filled": "已成交",
    "cancelled": "已撤销",
    "expired": "已失效",
    "rejected": "已拒绝",
}

# 内置 ETF 池：代码 → (名称, 跟踪指数, 年费率 %)。费率为管理费 + 托管费的估计值。
DEFAULT_POOL: dict[str, tuple[str, str, float]] = {
    "510300": ("沪深300ETF", "000300", 0.20),
    "510050": ("上证50ETF", "000016", 0.20),
    "510500": ("中证500ETF", "000905", 0.20),
    "512100": ("中证1000ETF", "000852", 0.20),
    "588000": ("科创50ETF", "000688", 0.20),
    "159949": ("创业板50ETF", "399673", 0.20),
    "512890": ("红利低波ETF", "H30269", 0.20),
}

DISCLAIMER = (
    "ETF 价格由跟踪指数代理：指数为价格指数，未登记股息率时不含分红（宽基约低估 1–3%/年，"
    "红利类更多），也不含折溢价与跟踪误差。模拟结果不构成投资建议。"
)


# ---------------------------------------------------------------- 工具
def now_cn() -> datetime:
    """当前北京时间。"""
    return datetime.now(CN_TZ)


def next_day(d: str) -> str:
    """ISO 日期的下一个自然日。"""
    return (date.fromisoformat(d) + timedelta(days=1)).isoformat()


def eff_date(now: datetime, kind: str) -> str:
    """按下单时刻计算委托最早作用的 K 线日期（作用于日期不早于它的第一根 K 线）。

    Args:
        now: 下单时刻（北京时间）。
        kind: 委托类型；尾盘单以 15:00 为界，其余（含止损止盈）以 09:30 为界。

    Returns:
        ISO 日期。
    """
    cutoff = CLOSE_CUTOFF if kind == "close" else OPEN_CUTOFF
    d = now.date() if now.time() < cutoff else now.date() + timedelta(days=1)
    return d.isoformat()


def _eff_after_settled(state: dict[str, Any], eff: str) -> str:
    """生效日不能早于已结算日之后的第一天（K 线已经结算过的日子不能再成交）。"""
    floor = next_day(state["last_settled"])
    return max(eff, floor)


def lots(x: float) -> int:
    """数量向下取整到整手。"""
    if x <= 0 or math.isnan(x):
        return 0
    return int(x // LOT) * LOT


def fee_of(cfg: dict[str, Any], amount: float) -> float:
    """按配置计算佣金（有最低佣金时取较大者）；不收印花税。"""
    fee = amount * cfg["commission"]
    if cfg["min_fee"] > 0:
        fee = max(fee, cfg["min_fee"])
    return round(fee, 2)


def week_key(d: str) -> str:
    """ISO 周编号，如 2026-W50。"""
    y, w, _ = date.fromisoformat(d).isocalendar()
    return f"{y}-W{w:02d}"


def month_key(d: str) -> str:
    """月份编号，如 2026-12。"""
    return d[:7]


def proxy_factor(etf: dict[str, Any], d: str) -> float:
    """代理价系数：比例 × 费率与股息的复利漂移（以登记日为基准）。"""
    days = (date.fromisoformat(d) - date.fromisoformat(etf["base_date"])).days
    drift = (1 + (etf["div"] - etf["fee"]) / 100) ** (days / 365)
    return etf["scale"] * drift


def proxy_bars(etf: dict[str, Any], df: pd.DataFrame) -> list[list[Any]]:
    """把指数日线换算成 ETF 代理价 K 线。

    Args:
        etf: ETF 登记信息。
        df: `practice.load_bars` 的结果。

    Returns:
        [[ISO 日期, 开, 高, 低, 收, 成交量], ...]，按日期升序；缺收盘价的行跳过，缺开高低时用收盘补。
    """
    out: list[list[Any]] = []
    for row in df.itertuples(index=False):
        c = row.close
        if c is None or pd.isna(c) or c <= 0:
            continue
        o = c if pd.isna(row.open) else row.open
        h = max(c, o) if pd.isna(row.high) else row.high
        lo = min(c, o) if pd.isna(row.low) else row.low
        d = row.date.isoformat()
        f = proxy_factor(etf, d)
        vol = 0.0 if row.volume is None or pd.isna(row.volume) else float(row.volume)
        out.append([d, *(round(float(v) * f, 4) for v in (o, h, lo, c)), vol])
    return out


# ---------------------------------------------------------------- 账户存取
def load_state() -> dict[str, Any]:
    """读取账户；不存在时退出。"""
    if not STATE.exists():
        sys.exit("还没有模拟盘账户，先运行 init")
    return json.loads(STATE.read_text(encoding="utf-8"))


def save_state(state: dict[str, Any]) -> None:
    """写回账户。"""
    ACC.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(STATE)


def new_state(
    cash: float,
    cfg: dict[str, Any],
    etfs: dict[str, dict[str, Any]],
    last_settled: str,
    bench_close: float,
    now: datetime,
) -> dict[str, Any]:
    """建一个新账户。

    Args:
        cash: 初始资金。
        cfg: 成本与基准配置（commission / min_fee / slippage / bench）。
        etfs: ETF 池。
        last_settled: 开户时最新已同步的交易日，之后的 K 线才参与结算。
        bench_close: 基准指数在该日的收盘。
        now: 开户时刻。

    Returns:
        账户状态。
    """
    return {
        "version": 1,
        "created_at": now.isoformat(timespec="seconds"),
        "config": {**cfg, "init_cash": cash},
        "etfs": etfs,
        "cash": cash,
        "units": cash,
        "positions": {},
        "orders": [],
        "trades": [],
        "dca": [],
        "flows": [],
        "notes": [],
        "events": [],
        "nav": [
            {
                "date": last_settled,
                "equity": cash,
                "cash": cash,
                "unit_nav": 1.0,
                "bench": bench_close,
                "pv": {},
            }
        ],
        "last_settled": last_settled,
        "next_id": 1,
    }


def _new_id(state: dict[str, Any], prefix: str) -> str:
    """分配委托或定投编号。"""
    n = state["next_id"]
    state["next_id"] = n + 1
    return f"{prefix}{n}"


def make_etf(
    name: str, index: str, fee: float, div: float, scale: float, base_date: str
) -> dict[str, Any]:
    """组装一条 ETF 登记信息。"""
    return {
        "name": name,
        "index": index,
        "fee": fee,
        "div": div,
        "scale": scale,
        "base_date": base_date,
    }


# ---------------------------------------------------------------- 委托
def place_order(
    state: dict[str, Any],
    now: datetime,
    *,
    code: str,
    side: str | None,
    mode: str,
    value: float | None,
    kind: str,
    price: float | None = None,
    valid: int | None = None,
    if_above: float | None = None,
    if_below: float | None = None,
    stop: float | None = None,
    tp: float | None = None,
    view: str | None = None,
    conf: int | None = None,
    note: str | None = None,
    source: str = "user",
) -> dict[str, Any]:
    """校验并登记一笔委托。

    Args:
        state: 账户（原地修改）。
        now: 下单时刻（北京时间）。
        code: ETF 代码。
        side: buy / sell；`mode=target` 时可省略，成交时按目标判断方向。
        mode: amount（按金额买）/ shares（按份数）/ target（目标仓位占总资产比例）/ all（卖出全部）。
        value: 金额、份数或目标比例。
        kind: open / limit / stop / close。
        price: 限价或触发价。
        valid: 有效 K 线根数；缺省时开盘价、限价、尾盘单 1 根，触发单撤销前一直有效。
        if_above: 尾盘单条件：收盘价高于该价才成交。
        if_below: 尾盘单条件：收盘价低于该价才成交。
        stop: 买单成交后生效的止损价。
        tp: 买单成交后生效的止盈价。
        view: 观点 long / short / neutral。
        conf: 置信度 1–5。
        note: 理由。
        source: user / dca / rebalance。

    Returns:
        委托记录。

    Raises:
        ValueError: 参数不合法。
    """
    if code not in state["etfs"]:
        raise ValueError(f"{code} 不在 ETF 池里，先 etf add")
    if kind not in KINDS:
        raise ValueError(f"委托类型只能是 {'/'.join(KINDS)}")
    if mode not in ("amount", "shares", "target", "all"):
        raise ValueError("数量方式只能是 amount / shares / target / all")
    if mode == "target":
        if kind not in ("open", "close"):
            raise ValueError("目标仓位只能用开盘价或尾盘收盘价成交")
        if value is None or not 0 <= value <= 1:
            raise ValueError("目标仓位需在 [0, 1] 之间")
        side = None
    else:
        if side not in ("buy", "sell"):
            raise ValueError("需要指定 --side buy|sell")
        if mode == "all" and side != "sell":
            raise ValueError("--all 只用于卖出")
        if mode == "amount" and side != "buy":
            raise ValueError("按金额只用于买入；卖出用 --shares 或 --all")
        if mode in ("amount", "shares") and (value is None or value <= 0):
            raise ValueError("数量需为正数")
        if mode == "shares" and int(value) % LOT:
            raise ValueError(f"份数需为 {LOT} 的整数倍")
    if kind in ("limit", "stop") and (price is None or price <= 0):
        raise ValueError("限价单和触发单需要 --price")
    if kind != "close" and (if_above is not None or if_below is not None):
        raise ValueError("收盘价条件只适用于尾盘单")
    if (stop is not None or tp is not None) and side == "sell":
        raise ValueError("随单止损止盈只用于买单")
    if mode == "target" and (stop is not None or tp is not None):
        raise ValueError("目标仓位委托不带止损止盈，用 protect 单独设置")
    if stop is not None and tp is not None and stop >= tp:
        raise ValueError("止损价需低于止盈价")
    if valid is None:
        valid = None if kind == "stop" else 1
    elif valid < 1:
        raise ValueError("--valid 至少 1")
    eff = _eff_after_settled(state, eff_date(now, kind))
    o = {
        "id": _new_id(state, "O"),
        "code": code,
        "side": side,
        "mode": mode,
        "value": value,
        "kind": kind,
        "price": price,
        "valid": valid,
        "if_above": if_above,
        "if_below": if_below,
        "stop": stop,
        "tp": tp,
        "eff": eff,
        "placed_at": now.isoformat(timespec="seconds"),
        "status": "open",
        "cancel_eff": None,
        "reason": None,
        "fill": None,
        "view": view,
        "conf": conf,
        "note": note,
        "source": source,
    }
    state["orders"].append(o)
    return o


def cancel_order(state: dict[str, Any], oid: str, now: datetime) -> str:
    """撤单：撤单时刻按同类委托的时限计算生效日，生效前已作用的 K 线照常撮合。

    Returns:
        结果说明。

    Raises:
        ValueError: 委托不存在或已结束。
    """
    o = next((x for x in state["orders"] if x["id"] == oid), None)
    if o is None:
        raise ValueError(f"没有委托 {oid}")
    if o["status"] != "open":
        raise ValueError(f"委托 {oid} 已{STATUS_CN[o['status']]}")
    ceff = _eff_after_settled(state, eff_date(now, o["kind"]))
    if ceff <= o["eff"]:
        o["status"] = "cancelled"
        o["reason"] = "用户撤单"
        return f"委托 {oid} 已撤销"
    o["cancel_eff"] = ceff
    return f"委托 {oid} 将从 {ceff} 起撤销（之前的 K 线照常撮合）"


def set_protect(state: dict[str, Any], code: str, stop: Any, tp: Any, now: datetime) -> str:
    """设置持仓止损止盈，按 09:30 时限生效。

    Args:
        state: 账户（原地修改）。
        code: ETF 代码。
        stop: 新止损价；None 表示清除；"keep" 表示不变。
        tp: 新止盈价；同上。
        now: 设置时刻。

    Returns:
        结果说明。

    Raises:
        ValueError: 没有持仓或价位不合法。
    """
    pos = state["positions"].get(code)
    if not pos:
        raise ValueError(f"{code} 没有持仓；新开仓的止损止盈随买单 --stop/--tp 设置")
    pend = pos.get("pending") or {"stop": "keep", "tp": "keep"}
    if stop != "keep":
        pend["stop"] = stop
    if tp != "keep":
        pend["tp"] = tp
    s = pos["stop"] if pend["stop"] == "keep" else pend["stop"]
    t = pos["tp"] if pend["tp"] == "keep" else pend["tp"]
    if s is not None and t is not None and s >= t:
        raise ValueError("止损价需低于止盈价")
    pend["from"] = _eff_after_settled(state, eff_date(now, "stop"))
    pos["pending"] = pend
    return f"{code} 止损 {_fmt_px(s)} 止盈 {_fmt_px(t)}，从 {pend['from']} 的 K 线起生效"


def _fmt_px(v: float | None) -> str:
    """价格显示，空值显示为 -。"""
    return "-" if v is None else f"{v:.3f}"


def add_dca(
    state: dict[str, Any], now: datetime, code: str, amount: float, every: str, day: int
) -> dict[str, Any]:
    """登记定投计划：每周或每月第一根符合条件的 K 线生成一笔尾盘收盘价买单。

    Raises:
        ValueError: 参数不合法。
    """
    if code not in state["etfs"]:
        raise ValueError(f"{code} 不在 ETF 池里")
    if amount <= 0:
        raise ValueError("定投金额需为正数")
    if every not in ("week", "month"):
        raise ValueError("--every 只能是 week / month")
    if every == "month" and not 1 <= day <= 20:
        raise ValueError("--day 需在 1–20 之间（避免月末无交易日时跳过）")
    plan = {
        "id": _new_id(state, "D"),
        "code": code,
        "amount": amount,
        "every": every,
        "day": day,
        "start": _eff_after_settled(state, eff_date(now, "close")),
        "last_key": None,
        "active": True,
    }
    state["dca"].append(plan)
    return plan


def cash_flow(state: dict[str, Any], amount: float, now: datetime) -> str:
    """入金（正）或出金（负），按最近一次结算的单位净值增减份额，收益按时间加权计算。

    Raises:
        ValueError: 出金超过可用现金。
    """
    if amount < 0 and -amount > state["cash"]:
        raise ValueError(f"可用现金只有 {state['cash']:,.2f}")
    unit_nav = state["nav"][-1]["unit_nav"]
    state["cash"] += amount
    state["units"] += amount / unit_nav
    state["flows"].append(
        {
            "date": state["last_settled"],
            "at": now.isoformat(timespec="seconds"),
            "amount": amount,
        }
    )
    return f"{'入金' if amount > 0 else '出金'} {abs(amount):,.2f}，现金 {state['cash']:,.2f}"


def plan_rebalance(
    state: dict[str, Any],
    now: datetime,
    weights: dict[str, float],
    kind: str,
    note: str | None,
) -> list[dict[str, Any]]:
    """按目标权重生成一组目标仓位委托；未列出的持仓目标为 0。

    Raises:
        ValueError: 权重不合法。
    """
    if kind not in ("open", "close"):
        raise ValueError("再平衡只能用开盘价或尾盘收盘价")
    if any(w < 0 for w in weights.values()) or sum(weights.values()) > 1 + 1e-9:
        raise ValueError("权重需非负且合计不超过 1")
    codes = list(dict.fromkeys([*state["positions"], *weights]))
    return [
        place_order(
            state,
            now,
            code=c,
            side=None,
            mode="target",
            value=weights.get(c, 0.0),
            kind=kind,
            note=note,
            source="rebalance",
        )
        for c in codes
    ]


# ---------------------------------------------------------------- 结算
class _Day:
    """单个交易日的撮合上下文。"""

    def __init__(
        self,
        d: str,
        rows: dict[str, list[Any]],
        hist: dict[str, list[float]],
    ) -> None:
        """Args:
        d: 日期。
        rows: 代码 → 当日 [日期, 开, 高, 低, 收, 量]。
        hist: 代码 → 当日之前的收盘序列（升序）。
        """
        self.d = d
        self.rows = rows
        self.hist = hist
        self.bought: dict[str, int] = defaultdict(int)
        self.stopped: set[str] = set()
        self.ev: list[str] = []

    def pre_ret(self, code: str, n: int) -> float | None:
        """当日之前 n 日的涨跌幅（到前一日收盘）。"""
        h = self.hist.get(code) or []
        if len(h) <= n:
            return None
        return h[-1] / h[-1 - n] - 1


def _equity(state: dict[str, Any], day: _Day, col: int) -> float:
    """按当日某个价位（1 开盘 / 4 收盘）计算总资产。"""
    v = state["cash"]
    for code, pos in state["positions"].items():
        v += pos["shares"] * day.rows[code][col]
    return v


def _side_of(state: dict[str, Any], o: dict[str, Any], day: _Day, col: int) -> str | None:
    """委托方向；目标仓位委托按当前市值与目标比较，差额不足一手时返回 None。"""
    if o["mode"] != "target":
        return o["side"]
    px = day.rows[o["code"]][col]
    pos = state["positions"].get(o["code"])
    cur = (pos["shares"] if pos else 0) * px
    diff = o["value"] * _equity(state, day, col) - cur
    if o["value"] == 0 and pos:
        return "sell"
    if abs(diff) < LOT * px:
        return None
    return "buy" if diff > 0 else "sell"


def _execute(
    state: dict[str, Any],
    o: dict[str, Any] | None,
    code: str,
    side: str,
    raw: float,
    day: _Day,
    reason: str,
    *,
    slip: bool,
    col: int,
    shares_hint: int | None = None,
) -> bool:
    """按价格成交一笔委托（或止损止盈），维护现金、持仓、成本与成交记录。

    Args:
        state: 账户（原地修改）。
        o: 委托；止损止盈触发时为 None。
        code: ETF 代码。
        side: buy / sell。
        raw: 未计滑点的成交参考价。
        day: 撮合上下文。
        reason: 成交原因。
        slip: 是否计滑点（限价成交不计）。
        col: 目标仓位计算用的价位列（1 开盘 / 4 收盘）。
        shares_hint: 止损止盈卖出的份数。

    Returns:
        是否成交；未成交时委托被拒绝并记事件。
    """
    cfg = state["config"]
    s = cfg["slippage"] if slip else 0.0
    px = round(raw * (1 + s) if side == "buy" else raw * (1 - s), 3)
    pos = state["positions"].get(code)
    name = state["etfs"][code]["name"]

    def reject(why: str) -> bool:
        """拒单并记事件。"""
        if o is not None:
            o["status"] = "rejected"
            o["reason"] = why
            day.ev.append(f"委托 {o['id']} {name} 未成交：{why}")
        return False

    if side == "buy":
        if o is None:
            return False
        if o["mode"] == "amount":
            want = lots(o["value"] / (px * (1 + cfg["commission"])))
        elif o["mode"] == "shares":
            want = int(o["value"])
        else:
            cur = (pos["shares"] if pos else 0) * day.rows[code][col]
            gap = o["value"] * _equity(state, day, col) - cur
            want = lots(gap / (px * (1 + cfg["commission"])))
        n = lots(state["cash"] / (px * (1 + cfg["commission"])))
        n = min(want, n)
        while n > 0 and n * px + fee_of(cfg, n * px) > state["cash"] + 1e-9:
            n -= LOT
        if n <= 0:
            return reject("资金不足一手" if want > 0 else "金额不足一手")
        amount = n * px
        fee = fee_of(cfg, amount)
        state["cash"] -= amount + fee
        if pos is None:
            pos = {
                "shares": 0,
                "cost": 0.0,
                "open_date": day.d,
                "stop": None,
                "tp": None,
                "pending": None,
            }
            state["positions"][code] = pos
        pos["shares"] += n
        pos["cost"] += amount + fee
        day.bought[code] += n
        if o["stop"] is not None or o["tp"] is not None:
            pend = pos.get("pending") or {"stop": "keep", "tp": "keep"}
            if o["stop"] is not None:
                pend["stop"] = o["stop"]
            if o["tp"] is not None:
                pend["tp"] = o["tp"]
            pend["from"] = next_day(day.d)
            pos["pending"] = pend
        realized = 0.0
    else:
        sellable = (pos["shares"] if pos else 0) - day.bought[code]
        if sellable <= 0:
            return reject("当日买入不可卖（T+1）" if pos else "没有持仓")
        if shares_hint is not None:
            n = shares_hint
        elif o is None or o["mode"] == "all":
            n = sellable
        elif o["mode"] == "shares":
            n = int(o["value"])
        elif o["value"] == 0:
            n = sellable
        else:
            cur = pos["shares"] * day.rows[code][col]
            gap = cur - o["value"] * _equity(state, day, col)
            n = lots(gap / px)
        n = min(n, sellable)
        if n <= 0:
            return reject("卖出数量不足一手")
        amount = n * px
        fee = fee_of(cfg, amount)
        avg = pos["cost"] / pos["shares"]
        realized = amount - fee - avg * n
        state["cash"] += amount - fee
        pos["cost"] -= avg * n
        pos["shares"] -= n
        if pos["shares"] == 0:
            del state["positions"][code]
    if o is not None:
        o["status"] = "filled"
        o["fill"] = {"date": day.d, "price": px, "shares": n, "fee": fee}
    state["trades"].append(
        {
            "order_id": None if o is None else o["id"],
            "date": day.d,
            "code": code,
            "side": side,
            "shares": n,
            "price": px,
            "amount": round(amount, 2),
            "fee": fee,
            "slip_cost": round(abs(px - raw) * n, 2),
            "realized": round(realized, 2),
            "reason": reason,
            "pre5": day.pre_ret(code, 5),
            "pre20": day.pre_ret(code, 20),
            "source": "protect" if o is None else o["source"],
        }
    )
    verb = "买入" if side == "buy" else "卖出"
    oid = f"委托 {o['id']} " if o is not None else ""
    day.ev.append(f"{oid}{reason}{verb} {name} {n} 份 @ {px:.3f}，费用 {fee:.2f}")
    return True


def _active(state: dict[str, Any], kind: str, d: str) -> list[dict[str, Any]]:
    """当日对某类委托有效的待成交委托（按下单顺序）。"""
    return [
        o for o in state["orders"] if o["status"] == "open" and o["kind"] == kind and o["eff"] <= d
    ]


def _run_phase(state: dict[str, Any], kind: str, day: _Day) -> None:
    """撮合一类委托：同阶段内先卖后买。"""
    col = 4 if kind == "close" else 1
    act = _active(state, kind, day.d)
    sides = {o["id"]: _side_of(state, o, day, col) for o in act}
    for want in ("sell", "buy"):
        for o in act:
            if o["status"] != "open" or sides[o["id"]] != want:
                continue
            _, op, hi, lo, cl, _ = day.rows[o["code"]]
            code = o["code"]
            if kind == "open":
                _execute(state, o, code, want, op, day, "开盘价", slip=True, col=col)
            elif kind == "limit":
                lim = o["price"]
                if want == "buy" and lo <= lim:
                    _execute(state, o, code, want, min(op, lim), day, "限价", slip=False, col=col)
                elif want == "sell" and hi >= lim:
                    _execute(state, o, code, want, max(op, lim), day, "限价", slip=False, col=col)
            elif kind == "stop":
                trig = o["price"]
                if want == "buy" and hi >= trig:
                    _execute(
                        state, o, code, want, max(op, trig), day, "突破触发", slip=True, col=col
                    )
                elif want == "sell" and lo <= trig:
                    _execute(
                        state, o, code, want, min(op, trig), day, "跌破触发", slip=True, col=col
                    )
            else:
                ca, cb = o["if_above"], o["if_below"]
                name = state["etfs"][code]["name"]
                if code in day.stopped:
                    o["status"], o["reason"] = "cancelled", "当日已触发止损/止盈"
                    day.ev.append(f"委托 {o['id']} {name} 尾盘单取消：当日已触发止损/止盈")
                elif (ca is not None and cl <= ca) or (cb is not None and cl >= cb):
                    cond = f"> {ca}" if ca is not None else f"< {cb}"
                    o["status"], o["reason"] = "cancelled", f"收盘 {cl:.3f} 未满足 {cond}"
                    day.ev.append(f"委托 {o['id']} {name} 尾盘单取消：收盘 {cl:.3f} 未满足 {cond}")
                else:
                    tag = "收盘价（条件满足）" if ca is not None or cb is not None else "收盘价"
                    _execute(state, o, code, want, cl, day, tag, slip=True, col=col)
    for o in act:
        if o["status"] == "open" and sides[o["id"]] is None:
            o["status"], o["reason"] = "filled", "目标仓位已满足，无需成交"
            day.ev.append(
                f"委托 {o['id']} {state['etfs'][o['code']]['name']} 目标仓位已满足，无需成交"
            )


def _run_protect(state: dict[str, Any], day: _Day) -> None:
    """检查持仓止损止盈：只卖可卖份额，触发价为 min/max(开盘, 设定价)。"""
    for code in list(state["positions"]):
        pos = state["positions"][code]
        sellable = pos["shares"] - day.bought[code]
        if sellable <= 0:
            continue
        _, op, hi, lo, _, _ = day.rows[code]
        if pos["stop"] is not None and lo <= pos["stop"]:
            raw, why = min(op, pos["stop"]), "止损"
        elif pos["tp"] is not None and hi >= pos["tp"]:
            raw, why = max(op, pos["tp"]), "止盈"
        else:
            continue
        _execute(state, None, code, "sell", raw, day, why, slip=True, col=1, shares_hint=sellable)
        day.stopped.add(code)


def _relevant(state: dict[str, Any]) -> set[str]:
    """结算需要 K 线的 ETF：有持仓、待成交委托或启用中的定投计划。"""
    codes = set(state["positions"])
    codes |= {o["code"] for o in state["orders"] if o["status"] == "open"}
    codes |= {p["code"] for p in state["dca"] if p["active"]}
    return codes


def _process_day(state: dict[str, Any], day: _Day) -> None:
    """撮合一个交易日：撤单与止损生效 → 定投 → 开盘 → 限价 → 止损止盈与触发 → 尾盘 → 记净值。"""
    d = day.d
    for o in state["orders"]:
        if o["status"] == "open" and o["cancel_eff"] and d >= o["cancel_eff"]:
            o["status"], o["reason"] = "cancelled", "用户撤单"
            day.ev.append(f"委托 {o['id']} 已撤销")
    for code, pos in state["positions"].items():
        pend = pos.get("pending")
        if pend and pend["from"] <= d:
            if pend["stop"] != "keep":
                pos["stop"] = pend["stop"]
            if pend["tp"] != "keep":
                pos["tp"] = pend["tp"]
            pos["pending"] = None
    for plan in state["dca"]:
        if not plan["active"] or d < plan["start"] or plan["code"] not in day.rows:
            continue
        if plan["every"] == "week":
            key = week_key(d)
        elif int(d[8:]) >= plan["day"]:
            key = month_key(d)
        else:
            continue
        if key == plan["last_key"]:
            continue
        plan["last_key"] = key
        o = {
            "id": _new_id(state, "O"),
            "code": plan["code"],
            "side": "buy",
            "mode": "amount",
            "value": plan["amount"],
            "kind": "close",
            "price": None,
            "valid": 1,
            "if_above": None,
            "if_below": None,
            "stop": None,
            "tp": None,
            "eff": d,
            "placed_at": f"{d}T00:00:00+08:00",
            "status": "open",
            "cancel_eff": None,
            "reason": None,
            "fill": None,
            "view": None,
            "conf": None,
            "note": f"定投计划 {plan['id']}",
            "source": "dca",
        }
        state["orders"].append(o)
    _run_phase(state, "open", day)
    _run_phase(state, "limit", day)
    _run_protect(state, day)
    _run_phase(state, "stop", day)
    _run_phase(state, "close", day)
    for o in state["orders"]:
        if o["status"] != "open" or o["eff"] > d:
            continue
        if o["kind"] in ("open", "close"):
            o["status"], o["reason"] = "expired", "当日未成交"
            day.ev.append(f"委托 {o['id']} 当日未成交，已失效")
        elif o["valid"] is not None:
            o["valid"] -= 1
            if o["valid"] <= 0:
                o["status"], o["reason"] = "expired", "有效期内未成交"
                day.ev.append(
                    f"委托 {o['id']} {KIND_CN[o['kind']]}单 {o['price']} 到期未成交，已失效"
                )


def settle_bars(
    state: dict[str, Any],
    bars: dict[str, list[list[Any]]],
    bench: dict[str, float],
    now: datetime,
) -> tuple[list[str], str | None]:
    """结算上次结算日之后、相关 ETF 都已有 K 线的交易日。

    Args:
        state: 账户（原地修改）。
        bars: ETF 代码 → 代理价 K 线（`proxy_bars` 格式，升序）。
        bench: 基准指数 日期 → 收盘；交易日以基准指数的日期为准。
        now: 当前时刻，晚于今天的 K 线不处理。

    Returns:
        (新事件列表（带日期前缀）, 等待数据时的说明或 None)。
    """
    idx = {c: {r[0]: i for i, r in enumerate(rows)} for c, rows in bars.items()}
    today = now.date().isoformat()
    dates = sorted(d for d in bench if state["last_settled"] < d <= today)
    out: list[str] = []
    waiting = None
    for d in dates:
        need = _relevant(state)
        missing = [c for c in sorted(need) if d not in idx.get(c, {})]
        if missing:
            names = "、".join(state["etfs"][c]["index"] for c in missing)
            waiting = f"{d} 指数 {names} 的日线尚未同步，结算停在 {state['last_settled']}"
            break
        rows = {c: bars[c][idx[c][d]] for c in bars if d in idx[c]}
        hist = {c: [r[4] for r in bars[c][max(0, idx[c][d] - 21) : idx[c][d]]] for c in rows}
        day = _Day(d, rows, hist)
        _process_day(state, day)
        pv = {c: round(p["shares"] * rows[c][4], 2) for c, p in state["positions"].items()}
        equity = state["cash"] + sum(pv.values())
        state["nav"].append(
            {
                "date": d,
                "equity": round(equity, 2),
                "cash": round(state["cash"], 2),
                "unit_nav": equity / state["units"] if state["units"] else 1.0,
                "bench": bench[d],
                "pv": pv,
            }
        )
        state["last_settled"] = d
        state["events"].extend({"date": d, "msg": m} for m in day.ev)
        out.extend(f"{d} {m}" for m in day.ev)
    return out, waiting


# ---------------------------------------------------------------- 数据库同步
def fetch_bars(
    conn: psycopg.Connection, state: dict[str, Any], codes: set[str] | list[str]
) -> dict[str, list[list[Any]]]:
    """读取若干 ETF 的完整代理价 K 线。"""
    cache: dict[str, pd.DataFrame] = {}
    out: dict[str, list[list[Any]]] = {}
    for c in codes:
        etf = state["etfs"][c]
        if etf["index"] not in cache:
            cache[etf["index"]] = load_bars(conn, etf["index"])
        out[c] = proxy_bars(etf, cache[etf["index"]])
    return out


def fetch_bench(conn: psycopg.Connection, code: str, since: str) -> dict[str, float]:
    """读取基准指数某日之后（含）的收盘。"""
    rows = conn.execute(
        "select trade_date, close_price from index_daily_bar "
        "where index_code=%s and trade_date>=%s and close_price is not null order by trade_date",
        (code, since),
    ).fetchall()
    return {d.isoformat(): float(c) for d, c in rows}


def sync(conn: psycopg.Connection, state: dict[str, Any], quiet: bool = False) -> str | None:
    """结算到最新已同步交易日并保存，打印新事件。

    Returns:
        等待数据时的说明。
    """
    bars = fetch_bars(conn, state, _relevant(state) | set(state["positions"]))
    bench = fetch_bench(conn, state["config"]["bench"], state["last_settled"])
    ev, waiting = settle_bars(state, bars, bench, now_cn())
    save_state(state)
    if not quiet:
        for m in ev:
            print(m)
        if waiting:
            print(f"等待数据同步：{waiting}")
    return waiting


def open_account() -> tuple[psycopg.Connection, dict[str, Any]]:
    """读取账户并结算到最新。"""
    state = load_state()
    conn = db()
    sync(conn, state)
    return conn, state


# ---------------------------------------------------------------- 展示
def status_text(state: dict[str, Any], prices: dict[str, float]) -> str:
    """账户、持仓、待成交委托与定投计划摘要。

    Args:
        state: 账户。
        prices: 代码 → 最新已结算收盘（代理价）。
    """
    nav = state["nav"]
    last = nav[-1]
    base = nav[0]
    # 按最新收盘现算总资产：结算后的入金 / 出金不会出现在最后一条净值记录里
    equity = state["cash"] + sum(
        p["shares"] * prices.get(c, 0.0) for c, p in state["positions"].items()
    )
    cash_pct = state["cash"] / equity if equity else 0.0
    lines = [
        f"[结算至 {state['last_settled']}]  总资产 {equity:,.2f}"
        f"  现金 {state['cash']:,.2f}（{cash_pct:.0%}）",
        f"累计收益（时间加权）{last['unit_nav'] - 1:+.2%}  基准 "
        f"{last['bench'] / base['bench'] - 1:+.2%}  自 {base['date']} 起",
    ]
    if state["positions"]:
        lines.append(
            f"\n{'代码':<8}{'名称':<12}{'份数':>9}{'成本价':>9}{'收盘':>9}{'市值':>13}"
            f"{'占比':>6}{'浮盈':>12}{'浮盈%':>8}  止损/止盈"
        )
        for code, p in state["positions"].items():
            px = prices.get(code)
            avg = p["cost"] / p["shares"]
            val = p["shares"] * px if px else float("nan")
            pnl = val - p["cost"]
            prot = f"{_fmt_px(p['stop'])}/{_fmt_px(p['tp'])}"
            if p["stop"] is not None and px:
                prot += f"（止损距收盘 {p['stop'] / px - 1:+.2%}）"
            if p.get("pending"):
                pend = p["pending"]
                ps = pend["stop"] if pend["stop"] != "keep" else p["stop"]
                pt = pend["tp"] if pend["tp"] != "keep" else p["tp"]
                prot += f"  待生效 {_fmt_px(ps)}/{_fmt_px(pt)}（{pend['from']} 起）"
            lines.append(
                f"{code:<8}{state['etfs'][code]['name']:<12}{p['shares']:>9}{avg:>9.3f}"
                f"{px:>9.3f}{val:>13,.2f}{val / equity:>6.0%}{pnl:>12,.2f}"
                f"{pnl / p['cost']:>8.2%}  {prot}"
            )
    else:
        lines.append("\n空仓")
    opens = [o for o in state["orders"] if o["status"] == "open"]
    if opens:
        lines.append("\n待成交委托：")
        lines += ["  " + order_line(state, o) for o in opens]
    plans = [p for p in state["dca"] if p["active"]]
    if plans:
        lines.append("定投计划：" + "；".join(dca_line(state, p) for p in plans))
    return "\n".join(lines)


def order_line(state: dict[str, Any], o: dict[str, Any]) -> str:
    """单笔委托的一行描述。"""
    name = state["etfs"][o["code"]]["name"]
    if o["mode"] == "target":
        qty = f"目标仓位 {o['value']:.0%}"
    elif o["mode"] == "all":
        qty = "全部"
    elif o["mode"] == "amount":
        qty = f"{o['value']:,.0f} 元"
    else:
        qty = f"{int(o['value'])} 份"
    side = {"buy": "买入", "sell": "卖出", None: "调仓"}[o["side"]]
    s = f"{o['id']} {side} {name} {qty} {KIND_CN[o['kind']]}"
    if o["price"] is not None:
        s += f" {o['price']:.3f}"
    if o["if_above"] is not None:
        s += f"（收盘 > {o['if_above']}）"
    if o["if_below"] is not None:
        s += f"（收盘 < {o['if_below']}）"
    if o["stop"] is not None or o["tp"] is not None:
        s += f" 随单止损 {_fmt_px(o['stop'])} 止盈 {_fmt_px(o['tp'])}"
    s += f"  {o['eff']} 起"
    if o["kind"] in ("limit", "stop"):
        s += "，撤销前有效" if o["valid"] is None else f"，剩余 {o['valid']} 根"
    if o["cancel_eff"]:
        s += f"，{o['cancel_eff']} 起撤销"
    s += f"  [{STATUS_CN[o['status']]}]"
    if o["fill"]:
        f = o["fill"]
        s += f" {f['date']} {f['shares']} 份 @ {f['price']:.3f}"
    elif o["reason"] and o["status"] != "open":
        s += f" {o['reason']}"
    return s


def dca_line(state: dict[str, Any], p: dict[str, Any]) -> str:
    """定投计划的一行描述。"""
    when = "每周第一个交易日" if p["every"] == "week" else f"每月 {p['day']} 日起第一个交易日"
    return (
        f"{p['id']} {state['etfs'][p['code']]['name']} {p['amount']:,.0f} 元 {when}尾盘"
        f"（{p['start']} 起，{'启用' if p['active'] else '停用'}）"
    )


def latest_prices(conn: psycopg.Connection, state: dict[str, Any]) -> dict[str, float]:
    """持仓 ETF 在已结算日的收盘（代理价）。"""
    out: dict[str, float] = {}
    bars = fetch_bars(conn, state, set(state["positions"]))
    for c, rows in bars.items():
        done = [r for r in rows if r[0] <= state["last_settled"]]
        if done:
            out[c] = done[-1][4]
    return out


def feature_df(rows: list[list[Any]]) -> pd.DataFrame:
    """用 `practice.features` 计算代理价 K 线的技术指标（day 列无意义，用 date 列标注）。"""
    n = len(rows)
    st = {"cursor": n, "hist": n}
    vault = {"bars": [r[1:5] for r in rows], "vol": [r[5] for r in rows]}
    df = features(st, vault)
    df["date"] = [r[0] for r in rows]
    return df


class DateLabel(DayLabel):
    """关键价位输出中用日期（月-日）标注 K 线位置。"""

    def tag(self, i: int) -> str:
        """紧凑写法。"""
        return str(self.days[i])[5:]

    def wide(self, i: int, width: int = 0) -> str:
        """带对齐的写法。"""
        return str(self.days[i])

    def span(self, i: int, j: int) -> str:
        """区间写法。"""
        return f"{str(self.days[i])[5:]}→{str(self.days[j])[5:]}"


def visible_rows(conn: psycopg.Connection, state: dict[str, Any], code: str) -> list[list[Any]]:
    """某只 ETF 截至已结算日的代理价 K 线。"""
    if code not in state["etfs"]:
        sys.exit(f"{code} 不在 ETF 池里")
    rows = fetch_bars(conn, state, [code])[code]
    return [r for r in rows if r[0] <= state["last_settled"]]


# ---------------------------------------------------------------- 报告
def _period_bounds(state: dict[str, Any], period: str, key: str | None) -> tuple[str, list[dict]]:
    """按周或月筛出区间内的净值记录。"""
    fn = week_key if period == "week" else month_key
    key = key or fn(state["last_settled"])
    rows = [r for r in state["nav"][1:] if fn(r["date"]) == key]
    return key, rows


def _max_dd(vals: list[float]) -> float:
    """最大回撤（负数）。"""
    peak, dd = -math.inf, 0.0
    for v in vals:
        peak = max(peak, v)
        dd = min(dd, v / peak - 1)
    return dd


def build_report(state: dict[str, Any], period: str, key: str | None) -> tuple[str, str]:
    """生成周报或月报 Markdown。

    Returns:
        (区间编号, Markdown 文本)。
    """
    key, rows = _period_bounds(state, period, key)
    title = f"# 模拟盘{'周' if period == 'week' else '月'}报 {key}\n"
    if not rows:
        return key, title + "\n区间内没有已结算的交易日。\n"
    nav = state["nav"]
    i0 = nav.index(rows[0])
    start = nav[i0 - 1]
    end = rows[-1]
    d0, d1 = rows[0]["date"], end["date"]
    in_p = [t for t in state["trades"] if d0 <= t["date"] <= d1]
    flows = sum(f["amount"] for f in state["flows"] if start["date"] <= f["date"] < d1)
    ret = end["unit_nav"] / start["unit_nav"] - 1
    bret = end["bench"] / start["bench"] - 1
    cum = end["unit_nav"] - 1
    bcum = end["bench"] / nav[0]["bench"] - 1
    seg = [start["unit_nav"]] + [r["unit_nav"] for r in rows]
    allv = [r["unit_nav"] for r in nav[: nav.index(end) + 1]]
    avg_eq = sum(r["equity"] for r in rows) / len(rows)
    turnover = sum(t["amount"] for t in in_p) / avg_eq if avg_eq else 0.0
    fees = sum(t["fee"] for t in in_p)
    slip = sum(t["slip_cost"] for t in in_p)
    cash_ratio = sum(r["cash"] / r["equity"] for r in rows if r["equity"]) / len(rows)
    P: list[str] = [title]
    P.append(f"\n区间 {d0} ~ {d1}（{len(rows)} 个交易日），基准 {state['config']['bench']}\n")
    P.append("\n| 指标 | 数值 |\n|---|---|\n")
    P.append(f"| 区间收益（时间加权） | {ret:+.2%} |\n| 基准区间涨跌 | {bret:+.2%} |\n")
    P.append(f"| 超额 | {ret - bret:+.2%} |\n| 累计收益 / 基准 | {cum:+.2%} / {bcum:+.2%} |\n")
    P.append(f"| 区间最大回撤 | {_max_dd(seg):.2%} |\n| 开户以来最大回撤 | {_max_dd(allv):.2%} |\n")
    P.append(f"| 期末总资产 | {end['equity']:,.2f} |\n| 区间资金进出 | {flows:,.2f} |\n")
    P.append(f"| 成交笔数 / 换手 | {len(in_p)} / {turnover:.0%} |\n")
    P.append(
        f"| 佣金 / 滑点成本 | {fees:,.2f} / {slip:,.2f}（合计占平均资产 {(fees + slip) / avg_eq:.3%}） |\n"
    )
    P.append(f"| 平均现金比例 | {cash_ratio:.0%} |\n")

    codes = sorted({*start["pv"], *end["pv"], *(t["code"] for t in in_p)})
    if codes:
        P.append(
            "\n## 各 ETF 盈亏贡献\n\n| ETF | 期初市值 | 期末市值 | 买入 | 卖出 | 盈亏 |\n|---|---|---|---|---|---|\n"
        )
        for c in codes:
            buy = sum(t["amount"] + t["fee"] for t in in_p if t["code"] == c and t["side"] == "buy")
            sell = sum(
                t["amount"] - t["fee"] for t in in_p if t["code"] == c and t["side"] == "sell"
            )
            v0, v1 = start["pv"].get(c, 0.0), end["pv"].get(c, 0.0)
            P.append(
                f"| {state['etfs'][c]['name']} | {v0:,.2f} | {v1:,.2f} | {buy:,.2f} | {sell:,.2f}"
                f" | {v1 - v0 - buy + sell:+,.2f} |\n"
            )
    if in_p:
        P.append(
            "\n## 成交\n\n| 日期 | ETF | 方向 | 份数 | 价格 | 金额 | 费用 | 原因 | 前5日 | 前20日 |\n"
        )
        P.append("|---|---|---|---|---|---|---|---|---|---|\n")
        for t in in_p:
            p5 = "-" if t["pre5"] is None else f"{t['pre5']:+.2%}"
            p20 = "-" if t["pre20"] is None else f"{t['pre20']:+.2%}"
            P.append(
                f"| {t['date']} | {state['etfs'][t['code']]['name']} | "
                f"{'买' if t['side'] == 'buy' else '卖'} | {t['shares']} | {t['price']:.3f} | "
                f"{t['amount']:,.2f} | {t['fee']:.2f} | {t['reason']} | {p5} | {p20} |\n"
            )
    buys = [t for t in in_p if t["side"] == "buy" and t["pre20"] is not None]
    placed = [
        o for o in state["orders"] if d0 <= o["placed_at"][:10] <= d1 and o["source"] == "user"
    ]
    P.append("\n## 行为统计\n\n")
    if buys:
        chase = sum(t["pre20"] > 0.05 for t in buys)
        dip = sum(t["pre20"] < -0.05 for t in buys)
        P.append(
            f"- 买入 {len(buys)} 笔：前 20 日涨超 5%（追涨）{chase} 笔，跌超 5%（低吸）{dip} 笔，"
            f"其余 {len(buys) - chase - dip} 笔\n"
        )
    stops = [t for t in in_p if t["source"] == "protect"]
    P.append(
        f"- 止损 / 止盈执行 {sum(t['reason'] == '止损' for t in stops)} / "
        f"{sum(t['reason'] == '止盈' for t in stops)} 次\n"
    )
    if placed:
        cnt = defaultdict(int)
        for o in placed:
            cnt[o["status"]] += 1
        P.append(
            "- 本区间下单 "
            + f"{len(placed)} 笔："
            + "，".join(f"{STATUS_CN[k]} {v}" for k, v in cnt.items())
            + "\n"
        )
    decisions = [o for o in placed if o["view"] or o["note"]]
    notes = [n for n in state["notes"] if d0 <= n["at"][:10] <= d1]
    if decisions or notes:
        P.append("\n## 决策日志\n\n")
        for o in decisions:
            P.append(
                f"- {o['placed_at'][:16].replace('T', ' ')} {order_line(state, o)}"
                f"  观点 {o['view'] or '-'} 置信度 {o['conf'] or '-'}  {o['note'] or ''}\n"
            )
        for n in notes:
            P.append(f"- {n['at'][:16].replace('T', ' ')} 笔记：{n['text']}\n")
    P.append(f"\n> {DISCLAIMER}\n")
    return key, "".join(P)


# ---------------------------------------------------------------- 命令
def _die(e: ValueError) -> None:
    """把参数错误转成退出信息。"""
    sys.exit(str(e))


def cmd_init(a: argparse.Namespace) -> None:
    """开户：登记内置 ETF 池，以最新已同步交易日为起点。"""
    if STATE.exists():
        if not a.reset:
            sys.exit("账户已存在；要重新开户加 --reset（旧账户会归档）")
        dest = ROOT / "archive" / now_cn().strftime("%Y%m%d-%H%M%S")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(ACC), str(dest))
        print(f"旧账户已归档到 {dest}")
    conn = db()
    names = index_names(conn)
    if a.bench not in names:
        sys.exit(f"基准 {a.bench} 不在 benchmark_index 里")
    row = conn.execute(
        "select max(trade_date) from index_daily_bar where index_code=%s and close_price is not null",
        (a.bench,),
    ).fetchone()
    last = row[0].isoformat()
    bench_close = fetch_bench(conn, a.bench, last)[last]
    etfs = {
        code: make_etf(name, idx, fee, 0.0, 0.001, last)
        for code, (name, idx, fee) in DEFAULT_POOL.items()
        if idx in names
    }
    cfg = {
        "commission": a.commission,
        "min_fee": a.min_fee,
        "slippage": a.slippage,
        "bench": a.bench,
    }
    state = new_state(a.cash, cfg, etfs, last, bench_close, now_cn())
    save_state(state)
    print(
        f"模拟盘已开户：初始资金 {a.cash:,.0f}，起点 {last}（之后的交易日参与结算），"
        f"基准 {names[a.bench]}（{a.bench}）"
    )
    print(
        f"成本：佣金 {a.commission:.4%}（最低 {a.min_fee:g} 元），滑点 {a.slippage:.4%}，无印花税"
    )
    print(f"ETF 池 {len(etfs)} 只，运行 etf list 查看。{DISCLAIMER}")


def cmd_etf(a: argparse.Namespace) -> None:
    """ETF 池：列出、登记、移除。"""
    state = load_state()
    conn = db()
    if a.action == "add":
        if not (a.code and a.name and a.index and a.fee is not None):
            sys.exit("etf add 需要 --code --name --index --fee")
        busy = (
            a.code in state["positions"]
            or any(o["code"] == a.code and o["status"] == "open" for o in state["orders"])
            or any(p["code"] == a.code and p["active"] for p in state["dca"])
        )
        if busy:
            sys.exit(f"{a.code} 有持仓、委托或定投，不能重新登记（会改变代理价）")
        names = index_names(conn)
        if a.index not in names:
            sys.exit(f"指数 {a.index} 不在 benchmark_index 里")
        last = state["last_settled"]
        df = load_bars(conn, a.index)
        df = df[(df["date"].astype(str) <= last) & df["close"].notna()]
        if df.empty:
            sys.exit(f"指数 {a.index} 在 {last} 之前没有日线")
        idx_close = float(df["close"].iloc[-1])
        scale = a.ref_price / idx_close if a.ref_price else 0.001
        state["etfs"][a.code] = make_etf(a.name, a.index, a.fee, a.div, scale, last)
        save_state(state)
        print(f"已登记 {a.code} {a.name} → {names[a.index]}（{a.index}），比例 {scale:.6g}")
    elif a.action == "remove":
        if a.code not in state["etfs"]:
            sys.exit(f"{a.code} 不在 ETF 池里")
        if a.code in _relevant(state):
            sys.exit(f"{a.code} 有持仓、委托或定投，不能移除")
        del state["etfs"][a.code]
        save_state(state)
        print(f"已移除 {a.code}")
    names = index_names(conn)
    bars = fetch_bars(conn, state, list(state["etfs"]))
    print(f"{'代码':<8}{'名称':<12}{'跟踪指数':<16}{'费率':>6}{'股息':>6}{'比例':>10}{'收盘':>9}")
    for code, e in state["etfs"].items():
        done = [r for r in bars[code] if r[0] <= state["last_settled"]]
        px = f"{done[-1][4]:.3f}" if done else "-"
        idx = f"{names.get(e['index'], '')}({e['index']})"
        print(
            f"{code:<8}{e['name']:<12}{idx:<16}{e['fee']:>5.2f}%{e['div']:>5.2f}%"
            f"{e['scale']:>10.6g}{px:>9}"
        )
    print(f"收盘为 {state['last_settled']} 的代理价。{DISCLAIMER}")


def cmd_status(a: argparse.Namespace) -> None:
    """账户状态。"""
    conn, state = open_account()
    print(status_text(state, latest_prices(conn, state)))


def cmd_quote(a: argparse.Namespace) -> None:
    """行情：不带 --code 列出 ETF 池涨跌，带 --code 显示最近 N 根 K 线。"""
    conn, state = open_account()
    if a.code:
        df = feature_df(visible_rows(conn, state, a.code)).tail(a.n)
        print(f"【{state['etfs'][a.code]['name']}】代理价")
        print(f"{'日期':<11}{'开':>9}{'高':>9}{'低':>9}{'收':>9}{'涨跌%':>8}{'量比20':>8}")
        for r in df.itertuples():
            print(
                f"{r.date:<11}{r.open:>9.3f}{r.high:>9.3f}{r.low:>9.3f}{r.close:>9.3f}"
                f"{r.chg:>8.2f}{r.vol_ratio:>8.2f}"
            )
        return
    bars = fetch_bars(conn, state, list(state["etfs"]))
    print(
        f"[{state['last_settled']}]  {'名称':<12}{'收盘':>9}{'1日':>8}{'5日':>8}{'20日':>8}{'60日':>8}"
    )
    for code, e in state["etfs"].items():
        c = [r[4] for r in bars[code] if r[0] <= state["last_settled"]]
        if not c:
            continue
        rets = "".join(
            f"{c[-1] / c[-1 - n] - 1:>+8.2%}" if len(c) > n else f"{'-':>8}" for n in (1, 5, 20, 60)
        )
        mark = " *" if code in state["positions"] else ""
        print(f"{code:<12}{e['name']:<12}{c[-1]:>9.3f}{rets}{mark}")


def cmd_ind(a: argparse.Namespace) -> None:
    """技术指标快照（代理价，口径与盘感练习相同）。"""
    conn, state = open_account()
    df = feature_df(visible_rows(conn, state, a.code))
    r = df.iloc[-1]
    c = r.close
    print(f"【{state['etfs'][a.code]['name']}】{r.date} 技术指标（代理价）")
    for n in (5, 10, 20, 60, 120):
        ma = df[f"ma{n}"]
        if not math.isnan(ma.iloc[-1]):
            slope = ma.iloc[-1] / ma.iloc[-6] - 1
            print(
                f"  MA{n:<3} {ma.iloc[-1]:9.3f}  收盘偏离 {c / ma.iloc[-1] - 1:+.2%}  5日斜率 {slope:+.2%}"
            )
    print(
        f"  MACD  DIF {r.dif:.4f}  DEA {r.dea:.4f}  柱 {r.macd:.4f}（前一日 {df.macd.iloc[-2]:.4f}）"
        f"{'金叉区' if r.dif > r.dea else '死叉区'}  {'零轴上' if r.dif > 0 else '零轴下'}"
    )
    print(f"  RSI6 {r.rsi6:.1f}  RSI14 {r.rsi14:.1f}   KDJ  K {r.k:.1f}  D {r.d:.1f}  J {r.j:.1f}")
    print(
        f"  BOLL 上 {r.boll_up:.3f} 中 {r.ma20:.3f} 下 {r.boll_low:.3f}  %b {r.pctb:.2f}  带宽 {r.bandwidth:.2%}"
    )
    print(f"  ATR14 {r.atr14:.3f}（{r.atr14 / c:.2%}）  量比 当日/前20日 {r.vol_ratio:.2f}")
    for line in trend_volume_lines(df):
        print(line)
    print(
        "  区间涨跌 "
        + "  ".join(f"{n}日 {c / df.close.iloc[-1 - n] - 1:+.2%}" for n in (5, 20, 60, 120))
    )
    for n in (60, 120, 250):
        hh, ll = df.high.iloc[-n:].max(), df.low.iloc[-n:].min()
        print(f"  {n}日 高 {hh:.3f} 低 {ll:.3f}  当前位于区间 {(c - ll) / (hh - ll):.0%}")


def cmd_levels(a: argparse.Namespace) -> None:
    """支撑/阻力合成区间与止损候选（代理价，口径与盘感练习相同）。"""
    conn, state = open_account()
    df = feature_df(visible_rows(conn, state, a.code))
    p = state["positions"].get(a.code)
    pos: dict[str, Any] = {"units": 0, "avg_cost": None, "stop": None, "open_idx": None}
    if p:
        pos = {
            "units": p["shares"],
            "avg_cost": p["cost"] / p["shares"],
            "stop": p["stop"],
            "open_idx": int((df["date"] < p["open_date"]).sum()),
        }
    title = f"【{state['etfs'][a.code]['name']}】{df['date'].iloc[-1]}"
    levels_report(df, title, a.lookback, a.zones, a.entry, pos, DateLabel(df["date"]), dp=3)


def check_protect_side(stop: float | None, tp: float | None, ref: float, what: str) -> None:
    """止损需低于参考价、止盈需高于参考价，否则退出（与盘感练习的方向检查一致）。"""
    if stop is not None and stop >= ref:
        sys.exit(f"止损价 {stop} 不低于{what} {ref:.3f}，方向不对")
    if tp is not None and tp <= ref:
        sys.exit(f"止盈价 {tp} 不高于{what} {ref:.3f}，方向不对")


def last_close(conn: psycopg.Connection, state: dict[str, Any], code: str) -> float:
    """某只 ETF 在已结算日的收盘（代理价）。"""
    rows = visible_rows(conn, state, code)
    if not rows:
        sys.exit(f"{code} 在 {state['last_settled']} 之前没有日线")
    return rows[-1][4]


def cmd_order(a: argparse.Namespace) -> None:
    """下单。"""
    conn, state = open_account()
    if a.stop is not None or a.tp is not None:
        if a.type in ("limit", "stop") and a.price:
            check_protect_side(a.stop, a.tp, a.price, "委托价")
        else:
            check_protect_side(a.stop, a.tp, last_close(conn, state, a.code), "最新收盘")
    modes = [
        ("amount", a.amount),
        ("shares", a.shares),
        ("target", a.target),
        ("all", True if a.all else None),
    ]
    given = [(m, v) for m, v in modes if v is not None]
    if len(given) != 1:
        sys.exit("--amount / --shares / --target / --all 需要且只能给一个")
    mode, value = given[0]
    try:
        o = place_order(
            state,
            now_cn(),
            code=a.code,
            side=a.side,
            mode=mode,
            value=None if mode == "all" else float(value),
            kind=a.type,
            price=a.price,
            valid=a.valid,
            if_above=a.if_close_above,
            if_below=a.if_close_below,
            stop=a.stop,
            tp=a.tp,
            view=a.view,
            conf=a.conf,
            note=a.note,
        )
    except ValueError as e:
        _die(e)
    save_state(state)
    print("已委托：" + order_line(state, o))
    print(status_text(state, latest_prices(conn, state)))


def cmd_protect(a: argparse.Namespace) -> None:
    """设置持仓止损止盈。"""
    conn, state = open_account()

    def parse(v: str | None) -> Any:
        """None 表示不变，none 表示清除。"""
        if v is None:
            return "keep"
        return None if v == "none" else float(v)

    stop, tp = parse(a.stop), parse(a.tp)
    if a.code in state["positions"]:
        check_protect_side(
            stop if isinstance(stop, float) else None,
            tp if isinstance(tp, float) else None,
            last_close(conn, state, a.code),
            "最新收盘",
        )
    try:
        msg = set_protect(state, a.code, stop, tp, now_cn())
    except ValueError as e:
        _die(e)
    save_state(state)
    print(msg)


def cmd_orders(a: argparse.Namespace) -> None:
    """列出委托。"""
    _, state = open_account()
    rows = state["orders"] if a.all else [o for o in state["orders"] if o["status"] == "open"]
    if not rows:
        print("没有待成交委托" if not a.all else "没有委托")
    for o in rows[-a.n :] if a.all else rows:
        print(order_line(state, o))


def cmd_cancel(a: argparse.Namespace) -> None:
    """撤单。"""
    _, state = open_account()
    try:
        msg = cancel_order(state, a.id, now_cn())
    except ValueError as e:
        _die(e)
    save_state(state)
    print(msg)


def cmd_dca(a: argparse.Namespace) -> None:
    """定投计划：add / list / off。"""
    _, state = open_account()
    if a.action == "add":
        if not (a.code and a.amount):
            sys.exit("dca add 需要 --code --amount")
        try:
            p = add_dca(state, now_cn(), a.code, a.amount, a.every, a.day)
        except ValueError as e:
            _die(e)
        print("已登记：" + dca_line(state, p))
    elif a.action == "off":
        p = next((x for x in state["dca"] if x["id"] == a.id), None)
        if p is None:
            sys.exit(f"没有定投计划 {a.id}")
        p["active"] = False
        print(f"已停用 {a.id}（已生成的当日委托不受影响）")
    save_state(state)
    for p in state["dca"]:
        print("  " + dca_line(state, p))


def cmd_rebalance(a: argparse.Namespace) -> None:
    """按目标权重再平衡。"""
    conn, state = open_account()
    weights: dict[str, float] = {}
    for part in a.weights.split(","):
        code, _, w = part.partition("=")
        if not w:
            sys.exit("权重格式：510300=0.5,510500=0.3")
        weights[code.strip()] = float(w)
    try:
        orders = plan_rebalance(state, now_cn(), weights, a.type, a.note)
    except ValueError as e:
        _die(e)
    save_state(state)
    for o in orders:
        print("已委托：" + order_line(state, o))
    print(status_text(state, latest_prices(conn, state)))


def cmd_cash(a: argparse.Namespace) -> None:
    """入金 / 出金。"""
    _, state = open_account()
    if (a.deposit is None) == (a.withdraw is None):
        sys.exit("--deposit / --withdraw 二选一")
    amount = a.deposit if a.deposit is not None else -a.withdraw
    try:
        msg = cash_flow(state, amount, now_cn())
    except ValueError as e:
        _die(e)
    save_state(state)
    print(msg)


def cmd_settle(a: argparse.Namespace) -> None:
    """结算到最新已同步交易日。"""
    state = load_state()
    before = state["last_settled"]
    conn = db()
    waiting = sync(conn, state)
    if state["last_settled"] == before and not waiting:
        print(f"没有新的交易日（已结算至 {before}）")
    print(status_text(state, latest_prices(conn, state)))


def cmd_trades(a: argparse.Namespace) -> None:
    """成交记录。"""
    _, state = open_account()
    rows = [t for t in state["trades"] if not a.since or t["date"] >= a.since]
    if not rows:
        print("没有成交")
    for t in rows:
        print(
            f"{t['date']} {'买入' if t['side'] == 'buy' else '卖出'} {state['etfs'][t['code']]['name']}"
            f" {t['shares']} 份 @ {t['price']:.3f} 金额 {t['amount']:,.2f} 费用 {t['fee']:.2f}"
            f" {t['reason']}" + (f" 实现盈亏 {t['realized']:+,.2f}" if t["side"] == "sell" else "")
        )


def cmd_note(a: argparse.Namespace) -> None:
    """记一条交易笔记（计划、反思）。"""
    state = load_state()
    state["notes"].append({"at": now_cn().isoformat(timespec="seconds"), "text": a.text})
    save_state(state)
    print("已记录")


def cmd_report(a: argparse.Namespace) -> None:
    """周报 / 月报，写入 reports/<编号>.md。"""
    _, state = open_account()
    key, md = build_report(state, a.period, a.key)
    out = ACC / "reports" / f"{key}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")
    print(md)
    print(f"已写入 {out}")


def build_parser() -> argparse.ArgumentParser:
    """命令行解析器。"""
    ap = argparse.ArgumentParser(description="场内 ETF 前向模拟盘（指数代理价）")
    sp = ap.add_subparsers(dest="cmd", required=True)
    x = sp.add_parser("init", help="开户")
    x.add_argument("--cash", type=float, default=1_000_000.0)
    x.add_argument("--commission", type=float, default=0.00005, help="佣金率，默认万 0.5")
    x.add_argument(
        "--min-fee", type=float, default=0.2, help="单笔最低佣金（元），默认 0.2，0 表示不设最低"
    )
    x.add_argument("--slippage", type=float, default=0.0005, help="滑点，默认万 5")
    x.add_argument("--bench", default="000300", help="基准指数")
    x.add_argument("--reset", action="store_true", help="归档旧账户后重新开户")
    x = sp.add_parser("etf", help="ETF 池：list / add / remove")
    x.add_argument("action", choices=["list", "add", "remove"], nargs="?", default="list")
    x.add_argument("--code")
    x.add_argument("--name")
    x.add_argument("--index", help="跟踪指数代码（须在 benchmark_index 里）")
    x.add_argument("--fee", type=float, help="年费率 %%（管理费 + 托管费）")
    x.add_argument("--div", type=float, default=0.0, help="年化股息率估计 %%")
    x.add_argument("--ref-price", type=float, help="真实 ETF 最近收盘价，用于让代理价贴近真实价位")
    sp.add_parser("status", help="账户、持仓、待成交委托")
    x = sp.add_parser("quote", help="ETF 池涨跌或单只 K 线")
    x.add_argument("--code")
    x.add_argument("--n", type=int, default=10)
    x = sp.add_parser("ind", help="技术指标快照")
    x.add_argument("--code", required=True)
    x = sp.add_parser("levels", help="支撑/阻力合成区间与止损候选")
    x.add_argument("--code", required=True)
    x.add_argument("--entry", type=float)
    x.add_argument("--lookback", type=int, default=60)
    x.add_argument("--zones", type=int, default=4)
    x = sp.add_parser("order", help="下单")
    x.add_argument("--code", required=True)
    x.add_argument("--side", choices=["buy", "sell"])
    x.add_argument("--amount", type=float, help="买入金额（元）")
    x.add_argument("--shares", type=int, help="份数（100 的整数倍）")
    x.add_argument("--target", type=float, help="目标仓位占总资产比例 0–1")
    x.add_argument("--all", action="store_true", help="卖出全部可卖份额")
    x.add_argument("--type", choices=list(KINDS), default="open")
    x.add_argument("--price", type=float, help="限价或触发价")
    x.add_argument("--valid", type=int, help="有效 K 线根数")
    x.add_argument("--if-close-above", type=float)
    x.add_argument("--if-close-below", type=float)
    x.add_argument("--stop", type=float, help="买入成交后生效的止损价")
    x.add_argument("--tp", type=float, help="买入成交后生效的止盈价")
    x.add_argument("--view", choices=["long", "short", "neutral"])
    x.add_argument("--conf", type=int, choices=[1, 2, 3, 4, 5])
    x.add_argument("--note")
    x = sp.add_parser("protect", help="设置持仓止损止盈（none 清除）")
    x.add_argument("--code", required=True)
    x.add_argument("--stop")
    x.add_argument("--tp")
    x = sp.add_parser("orders", help="委托列表")
    x.add_argument("--all", action="store_true", help="含已结束的委托")
    x.add_argument("--n", type=int, default=30)
    x = sp.add_parser("cancel", help="撤单")
    x.add_argument("id")
    x = sp.add_parser("dca", help="定投计划：add / list / off")
    x.add_argument("action", choices=["add", "list", "off"], nargs="?", default="list")
    x.add_argument("--code")
    x.add_argument("--amount", type=float)
    x.add_argument("--every", choices=["week", "month"], default="month")
    x.add_argument("--day", type=int, default=1, help="每月几号起（1–20）")
    x.add_argument("--id")
    x = sp.add_parser("rebalance", help="按目标权重再平衡")
    x.add_argument("--weights", required=True, help="如 510300=0.5,510500=0.3")
    x.add_argument("--type", choices=["open", "close"], default="open")
    x.add_argument("--note")
    x = sp.add_parser("cash", help="入金 / 出金")
    x.add_argument("--deposit", type=float)
    x.add_argument("--withdraw", type=float)
    sp.add_parser("settle", help="结算到最新已同步交易日")
    x = sp.add_parser("trades", help="成交记录")
    x.add_argument("--since")
    x = sp.add_parser("note", help="记交易笔记")
    x.add_argument("--text", required=True)
    x = sp.add_parser("report", help="周报 / 月报")
    x.add_argument("--period", choices=["week", "month"], default="week")
    x.add_argument("--key", help="如 2026-W50 或 2026-12，缺省为最近结算日所在区间")
    return ap


def main() -> None:
    """入口。"""
    sys.stdout.reconfigure(encoding="utf-8")
    a = build_parser().parse_args()
    globals()[f"cmd_{a.cmd}"](a)


if __name__ == "__main__":
    main()
