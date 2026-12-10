"""盘感练习引擎 `practice.py` 的指标测试（纯函数，不连数据库）。

运行（仓库根目录）::

    apps/api/.venv/Scripts/python.exe -m pytest scripts/trading_practice/test_practice.py
"""

from __future__ import annotations

import math
from typing import Any

import pandas as pd
import pytest
from practice import (
    DMI_PERIOD,
    FEATURE_DOC,
    INIT_CASH,
    Expr,
    features,
    parse_pct,
    plan_section,
    pyramid_flags,
    size_for_risk,
    step,
    trade_plan,
    trend_volume_lines,
    weekly_frame,
)


def frame(
    closes: list[float], vols: list[float] | None = None, spread: float = 1.0
) -> pd.DataFrame:
    """用收盘价序列构造已全部放出的 K 线并计算指标。

    Args:
        closes: 收盘价序列。
        vols: 成交量序列，缺省全为 100。
        spread: 高低价相对收盘价的上下幅度。

    Returns:
        `features` 的结果。
    """
    bars = [[c, c + spread, c - spread, c] for c in closes]
    state: dict[str, Any] = {"cursor": len(bars), "hist": len(bars)}
    vault = {"bars": bars, "vol": vols or [100.0] * len(bars)}
    return features(state, vault)


def test_new_variables_are_documented_and_computed() -> None:
    """新指标都登记在表达式变量表里，且 features 产出对应列。"""
    df = frame([100.0 + i for i in range(60)])
    for key in ("adx", "pdi", "mdi", "obv", "obv_ma20", "obv_r20"):
        assert key in FEATURE_DOC
        assert key in df.columns


def test_dmi_warmup_masks_early_rows() -> None:
    """+DI / −DI 前 N 根、ADX 前 2N−1 根不输出，之后有值。"""
    df = frame([100.0 + i for i in range(60)])
    n = DMI_PERIOD
    assert df.pdi.iloc[:n].isna().all()
    assert df.adx.iloc[: 2 * n - 1].isna().all()
    assert not math.isnan(df.pdi.iloc[n])
    assert not math.isnan(df.adx.iloc[2 * n - 1])


def test_steady_uptrend_has_high_adx_and_plus_di_on_top() -> None:
    """单边上涨：+DI 远高于 −DI，ADX 处于强趋势区。"""
    df = frame([100.0 + 2 * i for i in range(80)])
    last = df.iloc[-1]
    assert last.pdi > last.mdi
    assert last.mdi == pytest.approx(0.0, abs=1e-9)
    assert last.adx > 25


def test_steady_downtrend_has_minus_di_on_top() -> None:
    """单边下跌：−DI 在上。"""
    df = frame([300.0 - 2 * i for i in range(80)])
    last = df.iloc[-1]
    assert last.mdi > last.pdi
    assert last.adx > 25


def test_choppy_range_has_low_adx() -> None:
    """来回震荡且没有净方向：ADX 低于常用的 20 参考线。"""
    df = frame([100.0 + (3 if i % 2 else -3) for i in range(120)], spread=4.0)
    assert df.adx.iloc[-1] < 20


def test_obv_accumulates_signed_volume() -> None:
    """收涨加量、收跌减量、平盘不变，首根为 0。"""
    df = frame([10.0, 11.0, 10.5, 10.5, 12.0], vols=[5.0, 7.0, 3.0, 9.0, 2.0])
    assert df.obv.tolist() == [0.0, 7.0, 4.0, 4.0, 6.0]


def test_obv_ratio_is_independent_of_start() -> None:
    """净量比只看最近 20 根，与 OBV 从哪根起累计无关。"""
    closes = [100.0 + (i % 7) - (i % 3) for i in range(80)]
    vols = [50.0 + (i * 13) % 40 for i in range(80)]
    full = frame(closes, vols)
    tail = frame(closes[30:], vols[30:])
    assert full.obv_r20.iloc[-1] == pytest.approx(tail.obv_r20.iloc[-1])
    assert -1.0 <= full.obv_r20.iloc[-1] <= 1.0


def test_rule_expression_accepts_new_variables() -> None:
    """监控规则可以引用新变量与 prev_ 前缀。"""
    df = frame([100.0 + 2 * i for i in range(80)])
    assert Expr("adx>25 and pdi>mdi and prev_adx>0").eval_at(df, len(df) - 1)
    assert not Expr("obv<obv_ma20").eval_at(df, len(df) - 1)


def test_trend_volume_lines_report_warmup_and_values() -> None:
    """预热期给出说明，数据充足时给出 ADX 与 OBV 两行。"""
    short = trend_volume_lines(frame([100.0 + i for i in range(10)]))
    assert "预热中" in short[0] and "预热中" in short[1]
    full = trend_volume_lines(frame([100.0 + 2 * i for i in range(80)]))
    assert full[0].startswith("  DMI  ADX") and "+DI 在上" in full[0]
    assert "20 日均线上方" in full[1]


# ---------------------------------------------------------------- 交易计划与加仓纪律
def session(bars: list[list[float]], hist: int) -> tuple[dict[str, Any], dict[str, Any]]:
    """用给定 K 线构造一局刚开局的练习（第 0 天收盘），只含撮合需要的字段。"""
    state: dict[str, Any] = {
        "hist": hist,
        "cursor": hist,
        "allow_short": False,
        "cash": INIT_CASH,
        "units": 0.0,
        "stop": None,
        "tp": None,
        "pending": None,
        "nav": [[0, INIT_CASH, 0.0, bars[hist - 1][3]]],
        "trades": [],
        "decisions": [],
        "events": [],
        "rules": [],
        "pos_open_day": None,
        "avg_cost": 0.0,
        "roundtrips": [],
        "realized": 0.0,
        "costs": 0.0,
    }
    return state, {"bars": bars, "vol": [100.0] * len(bars)}


def order(target: float, stop: str | None = None, tp: str | None = None) -> dict[str, Any]:
    """一张开盘价挂单（与 cmd_order 写入的结构一致）。"""
    return {
        "target": target,
        "fill": "open",
        "limit": None,
        "valid": 1,
        "placed_day": 0,
        "if_above": None,
        "if_below": None,
        "stop": stop,
        "tp": tp,
    }


def test_parse_pct_accepts_plain_and_percent_sign() -> None:
    """1 和 1% 都表示 1%；超出范围退出。"""
    assert parse_pct("1") == pytest.approx(0.01)
    assert parse_pct("0.5%") == pytest.approx(0.005)
    with pytest.raises(SystemExit):
        parse_pct("0")
    with pytest.raises(SystemExit):
        parse_pct("abc")


def test_size_for_risk_long_short_and_cap() -> None:
    """1% 风险、止损距 4%：仓位 25%；止损高于入场为空头；超过满仓按满仓。"""
    w, dist, capped = size_for_risk(0.01, 100.0, 96.0)
    assert (w, round(dist, 4), capped) == (0.25, 0.04, False)
    w, _, _ = size_for_risk(0.01, 100.0, 103.0)
    assert w == -0.33
    w, _, capped = size_for_risk(0.02, 100.0, 99.0)
    assert (w, capped) == (1.0, True)


def test_trade_plan_long_short_and_wrong_side() -> None:
    """盈亏比与止损风险按方向计算；止损在盈利一侧时算不出风险。"""
    p = trade_plan(0.5, 100.0, 95.0, 115.0)
    assert p["dist"] == pytest.approx(0.05)
    assert p["risk"] == pytest.approx(0.025)
    assert p["rr"] == pytest.approx(3.0)
    s = trade_plan(-0.4, 100.0, 104.0, 90.0)
    assert s["risk"] == pytest.approx(0.016)
    assert s["rr"] == pytest.approx(2.5)
    bad = trade_plan(0.5, 100.0, 101.0, None)
    assert bad["risk"] is None and bad["rr"] is None


def test_pyramid_flags_long_and_short() -> None:
    """多头：低于均价加仓、规模变大、止损没上移都标记；空头方向相反。"""
    layers = [{"size": 0.5, "stop": 95.0}]
    assert pyramid_flags(1, 98.0, 100.0, 0.6, layers, 95.0) == ["亏损加仓", "倒金字塔", "止损未跟进"]
    assert pyramid_flags(1, 104.0, 100.0, 0.3, layers, 99.0) == []
    assert pyramid_flags(1, 104.0, 100.0, 0.3, layers, None) == ["止损未跟进"]
    short = [{"size": 0.4, "stop": 105.0}]
    assert pyramid_flags(-1, 96.0, 100.0, 0.2, short, 101.0) == []
    assert pyramid_flags(-1, 102.0, 100.0, 0.2, short, 106.0) == ["亏损加仓", "止损未跟进"]


def test_fill_review_add_flags_and_roundtrip_r() -> None:
    """建仓记录初始计划并按成交价回显盈亏比；加仓不跟进止损被标记；止损离场记实际 R。"""
    bars = [[100.0, 101.0, 99.0, 100.0]] * 3 + [
        [100.0, 103.0, 99.5, 102.0],
        [104.0, 106.0, 103.0, 105.0],
        [96.0, 96.0, 90.0, 92.0],
    ]
    state, vault = session(bars, hist=3)
    state["pending"] = order(0.5, stop="95", tp="115")
    ev = step(state, vault)
    assert any("盈亏比 3.0:1" in m for m in ev)
    assert state["entry_plan"]["stop"] == 95.0 and state["entry_plan"]["price"] == 100.0
    state["pending"] = order(0.8)
    ev = step(state, vault)
    assert state["trades"][-1]["flags"] == ["止损未跟进"]
    assert any("加仓提示：止损未跟进" in m for m in ev)
    step(state, vault)
    rt = state["roundtrips"][-1]
    assert rt["exit_reason"] == "止损" and rt["exit"] == 95.0
    assert (rt["entry"], rt["init_stop"], rt["init_tp"]) == (100.0, 95.0, 115.0)
    assert rt["r_mult"] < -1  # 加仓后整体亏损超过初始风险
    lines = "\n".join(plan_section(state["roundtrips"], state["trades"]))
    assert "建仓 1 次：没有初始止损 0 次，没有止盈目标 0 次，计划盈亏比低于 3:1 的 0 次" in lines
    assert "加仓 1 次：亏损加仓 0 次，倒金字塔 0 次，止损未跟进 1 次" in lines
    assert "| 1~3 | 多 | 100.00 | 95.0 | 115.0 | 3.0:1 | 95.00 止损 |" in lines


def test_plan_section_counts_entries_without_stop() -> None:
    """没有初始止损的建仓算不出计划盈亏比与实际 R。"""
    rts = [
        {
            "open_day": 1, "close_day": 4, "side": "long", "exit": 101.0, "exit_reason": "主动",
            "pnl": 500.0, "entry": 100.0, "init_stop": None, "init_tp": None, "r_mult": None,
        }
    ]  # fmt: skip
    lines = "\n".join(plan_section(rts, []))
    assert "没有初始止损 1 次，没有止盈目标 1 次" in lines
    assert "| - | - | - | 101.00 主动 | - |" in lines
    assert plan_section([], []) == []


# ---------------------------------------------------------------- 周线
def test_weekly_frame_groups_released_bars_only() -> None:
    """每 5 根合成一周，第 1 周从练习第 1 天开始；最早不满一周的丢弃；不用未放出的 K 线。"""
    bars = [[100.0 + i, 101.0 + i, 99.0 + i, 100.5 + i] for i in range(30)]
    state = {"hist": 12, "cursor": 19}
    vault = {"bars": bars, "vol": [10.0] * 30}
    wk = weekly_frame(state, vault)
    assert wk["week"].tolist() == [-1, 0, 1, 2]
    assert wk["first"].tolist() == [-9, -4, 1, 6]
    assert wk["last"].tolist() == [-5, 0, 5, 7]
    assert wk["partial"].tolist() == [False, False, False, True]
    last = wk.iloc[-1]
    assert (last.open, last.high, last.low, last.close) == (117.0, 119.0, 116.0, 118.5)
    assert last.vol == 20.0 and last.days == 2
    assert wk.iloc[2].close == bars[16][3]
