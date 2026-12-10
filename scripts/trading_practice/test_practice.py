"""盘感练习引擎 `practice.py` 的指标测试（纯函数，不连数据库）。

运行（仓库根目录）::

    apps/api/.venv/Scripts/python.exe -m pytest scripts/trading_practice/test_practice.py
"""

from __future__ import annotations

import math
from typing import Any

import pandas as pd
import pytest
from practice import DMI_PERIOD, FEATURE_DOC, Expr, features, trend_volume_lines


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
