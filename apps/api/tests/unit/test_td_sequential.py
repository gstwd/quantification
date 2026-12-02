"""DeMark TD 序列算法（domain/technical/td_sequential）的回归测试。"""

from __future__ import annotations

import math
import random

import pytest

from quant_etf_api.domain.technical.series import PriceSeries
from quant_etf_api.domain.technical.td_sequential import td_required_bars, td_sequential

_WINDOW = 40
_RISE = 40  # 前段上涨根数；第 _RISE 根起开始下跌
_SETUP_DONE = _RISE + 8  # 下跌第 9 根，买入结构完成


def _series(closes: list[float], lows: dict[int, float] | None = None) -> PriceSeries:
    """由收盘价构造序列：最高 / 最低价为收盘价 ±0.5%，lows 覆盖指定下标的最低价。"""
    low_values = [c * 0.995 for c in closes]
    for index, value in (lows or {}).items():
        low_values[index] = value
    return PriceSeries([c * 1.005 for c in closes], low_values, closes)


def _rise_then_fall(fall: int, rate: float = 0.97) -> list[float]:
    """前 _RISE 根每根 +1 点上涨，随后 fall 根按 rate 逐根下跌。"""
    closes = [100.0 + i for i in range(_RISE)]
    for _ in range(fall):
        closes.append(closes[-1] * rate)
    return closes


def _td(series: PriceSeries, t: int) -> dict[str, float | None]:
    """以测试窗口计算并断言有结果。"""
    out = td_sequential(series, t, _WINDOW)
    assert out is not None
    return out


class TestSetup:
    """结构计数、翻转与完美化。"""

    def test_buy_setup_completes_on_ninth_bar(self) -> None:
        """翻转后连续 9 根收盘低于 4 根前收盘：第 9 根计数 −9 且触发买入结构。"""
        series = _series(_rise_then_fall(12))
        before = _td(series, _SETUP_DONE - 1)
        assert before["setup_count"] == -8
        assert before["buy_setup"] == 0
        done = _td(series, _SETUP_DONE)
        assert done["setup_count"] == -9
        assert done["buy_setup"] == 1
        assert done["sell_setup"] == 0
        after = _td(series, _SETUP_DONE + 1)
        assert after["setup_count"] == -9
        assert after["buy_setup"] == 0

    def test_no_flip_no_count(self) -> None:
        """全程单边下跌、窗口内没有翻转时不开始计数。"""
        closes = [1000.0 * 0.99**i for i in range(80)]
        out = _td(_series(closes), 79)
        assert out["setup_count"] == 0
        assert out["buy_setup"] == 0

    def test_interruption_resets(self) -> None:
        """中途一根收盘高于 4 根前收盘时买入计数归零，并按翻转开始卖出计数。"""
        closes = _rise_then_fall(5)
        closes.append(closes[-5] * 1.01)
        out = _td(_series(closes), len(closes) - 1)
        assert out["setup_count"] == 1

    def test_perfected_and_tdst(self) -> None:
        """线性下跌满足完美化；TDST 阻力为 9 根结构内最高价。"""
        closes = _rise_then_fall(12)
        series = _series(closes)
        out = _td(series, _SETUP_DONE)
        assert out["setup_perfected"] == -1
        resistance = max(series.highs[_RISE : _SETUP_DONE + 1])
        expected = (closes[_SETUP_DONE] / resistance - 1.0) * 100.0
        assert out["tdst_resistance_distance_pct"] == pytest.approx(expected)
        assert out["tdst_support_distance_pct"] is None

    def test_not_perfected(self) -> None:
        """第 6、7 根最低价更低时不满足完美化。"""
        closes = _rise_then_fall(12)
        lows = {_RISE + 5: closes[_RISE + 5] * 0.7, _RISE + 6: closes[_RISE + 6] * 0.7}
        out = _td(_series(closes, lows), _SETUP_DONE)
        assert out["buy_setup"] == 1
        assert out["setup_perfected"] == 0


class TestCountdown:
    """计数 13、延后 13 与取消规则。"""

    def test_countdown_reaches_13(self) -> None:
        """结构第 9 根起持续满足条件：第 13 个计数 K 线触发并随后清零。"""
        series = _series(_rise_then_fall(25))
        assert _td(series, _SETUP_DONE)["countdown"] == -1
        assert _td(series, _SETUP_DONE + 11)["countdown"] == -12
        done = _td(series, _SETUP_DONE + 12)
        assert done["countdown"] == -13
        assert done["buy_countdown_13"] == 1
        after = _td(series, _SETUP_DONE + 13)
        assert after["countdown"] == 0
        assert after["buy_countdown_13"] == 0

    def test_deferred_13(self) -> None:
        """第 13 根最低价高于第 8 个计数 K 线收盘价时停在 12，下一根满足后才触发。"""
        closes = _rise_then_fall(25)
        bar8 = _SETUP_DONE + 7
        bar13 = _SETUP_DONE + 12
        series = _series(closes, {bar13: closes[bar8] * 1.01})
        deferred = _td(series, bar13)
        assert deferred["countdown"] == -12
        assert deferred["buy_countdown_13"] == 0
        done = _td(series, bar13 + 1)
        assert done["countdown"] == -13
        assert done["buy_countdown_13"] == 1

    def test_cancel_on_close_above_tdst(self) -> None:
        """收盘越过买入结构 TDST 阻力时取消买入计数。"""
        closes = _rise_then_fall(9)
        series_before = _series(closes)
        resistance = max(series_before.highs[_RISE : _SETUP_DONE + 1])
        assert _td(series_before, _SETUP_DONE)["countdown"] == -1
        closes.append(resistance * 1.01)
        out = _td(_series(closes), len(closes) - 1)
        assert out["countdown"] == 0
        assert out["tdst_resistance_distance_pct"] is not None
        assert out["tdst_resistance_distance_pct"] > 0

    def test_cancel_on_opposite_setup(self) -> None:
        """买入计数进行中出现卖出结构完成：买入计数取消并转为卖出计数。"""
        closes = _rise_then_fall(9)
        for _ in range(11):
            closes.append(closes[-1] * 1.02)
        series = _series(closes)
        sell_done = _SETUP_DONE + 11
        before = _td(series, sell_done - 1)
        assert before["countdown"] < 0
        assert before["setup_count"] == 8
        out = _td(series, sell_done)
        assert out["sell_setup"] == 1
        assert out["countdown"] == 1
        assert out["tdst_support_distance_pct"] is not None


class TestWindowAndSymmetry:
    """数据不足、参数校验与买卖镜像。"""

    def test_insufficient_bars(self) -> None:
        """不足 window + 5 根时返回 None。"""
        series = _series([100.0 + i for i in range(td_required_bars(_WINDOW) - 1)])
        assert td_sequential(series, td_required_bars(_WINDOW) - 2, _WINDOW) is None

    def test_window_too_short(self) -> None:
        """窗口短于 9 + 13 时拒绝。"""
        series = _series([100.0 + i for i in range(60)])
        with pytest.raises(ValueError):
            td_sequential(series, 59, 20)

    def test_mirror_symmetry(self) -> None:
        """价格取倒数并互换高低价后，买卖方向分量互换、带符号分量取反。"""
        rng = random.Random(11)
        closes = [3000.0]
        for _ in range(399):
            closes.append(closes[-1] * math.exp(rng.gauss(0.0, 0.012)))
        highs = [c * (1 + abs(rng.gauss(0, 0.006))) for c in closes]
        lows = [c * (1 - abs(rng.gauss(0, 0.006))) for c in closes]
        series = PriceSeries(highs, lows, closes)
        mirror = PriceSeries([1 / v for v in lows], [1 / v for v in highs], [1 / v for v in closes])
        events = 0
        for t in range(td_required_bars(120), 400):
            a = td_sequential(series, t, 120)
            b = td_sequential(mirror, t, 120)
            assert a is not None and b is not None
            assert b["setup_count"] == -a["setup_count"]
            assert b["countdown"] == -a["countdown"]
            assert b["setup_perfected"] == -a["setup_perfected"]
            assert (b["buy_setup"], b["sell_setup"]) == (a["sell_setup"], a["buy_setup"])
            assert (b["buy_countdown_13"], b["sell_countdown_13"]) == (
                a["sell_countdown_13"],
                a["buy_countdown_13"],
            )
            events += int(a["buy_setup"] or 0) + int(a["sell_setup"] or 0)
        assert events > 0
