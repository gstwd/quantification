"""DeMark TD 序列：结构（Setup 9）、完美化、TDST 与计数（Countdown 13）。

口径（以买入方向为例，卖出方向镜像）：

- 结构：收盘价低于 4 根前收盘价即计数；第 1 根还须满足看跌翻转（前一根收盘高于其 4 根前收盘），
  条件连续成立则递增，一旦中断归零；到 9 即结构完成，此后条件继续成立时计数停在 9，
  中断后才能重新开始。
- 完美化：完成当根判定第 8、9 根最低价的较小值不高于第 6、7 根最低价的较小值。
- TDST：买入结构完成时取 9 根结构内的最高价为阻力位，卖出结构完成时取最低价为支撑位，
  各保留窗口内最近一条。
- 计数：从结构第 9 根（含）起，统计收盘价不高于 2 根前最低价的 K 线（不要求连续）；
  计到 13 时还须满足当根最低价不高于第 8 个计数 K 线的收盘价，否则停在 12 等待（延后 13）。
  13 成立当根触发事件，随后计数清零。
- 取消与重启：反向结构完成、或收盘价越过本轮结构的 TDST（买入为收盘高于阻力位）时取消；
  同向新结构完成时从新结构重新计数（简化的 recycle，不比较两段结构的振幅）。

为使实时短上下文与回测长上下文结果一致，状态只从以目标日结尾的固定窗口起点开始回放，
窗口之前开始的结构或计数不会被继承。
"""

from __future__ import annotations

from quant_etf_api.domain.technical.series import PriceSeries

TD_OUTPUTS = (
    "setup_count",
    "countdown",
    "buy_setup",
    "sell_setup",
    "setup_perfected",
    "buy_countdown_13",
    "sell_countdown_13",
    "tdst_support_distance_pct",
    "tdst_resistance_distance_pct",
)

# 结构比较 i-4，翻转判定再往前一根（i-1 对 i-5），窗口首根需要向前 5 根数据
_SETUP_LAG = 4
_PRE_BARS = _SETUP_LAG + 1
_SETUP_LEN = 9
_COUNTDOWN_LEN = 13
_COUNTDOWN_LAG = 2
_QUALIFIER_BAR = 8


def td_required_bars(window: int) -> int:
    """返回计算 TD 序列所需的 K 线根数。

    Args:
        window: 状态回放窗口（交易日）。

    Returns:
        所需 K 线根数（窗口加翻转判定所需的前置根数）。
    """
    return window + _PRE_BARS


def td_sequential(series: PriceSeries, t: int, window: int) -> dict[str, float | None] | None:
    """回放固定窗口，计算目标日 t 的 TD 序列全部分量。

    Args:
        series: 已清洗的高低收序列。
        t: 目标日下标。
        window: 状态回放窗口（交易日），不小于结构加计数的最短长度。

    Returns:
        各分量取值：setup_count（−9~+9，负为买入结构）、countdown（−13~+13，负为买入计数）、
        buy_setup / sell_setup / buy_countdown_13 / sell_countdown_13（当根触发为 1）、
        setup_perfected（当根完成且完美化时为 ±1）、TDST 支撑 / 阻力的收盘距离百分比
        （窗口内无对应 TDST 时为 None）；数据不足时返回 None。

    Raises:
        ValueError: 窗口过短。
    """
    if window < _SETUP_LEN + _COUNTDOWN_LEN:
        raise ValueError(f"TD 序列回放窗口不得小于 {_SETUP_LEN + _COUNTDOWN_LEN}")
    if t + 1 < td_required_bars(window):
        return None
    highs, lows, closes = series.highs, series.lows, series.closes

    buy_streak = 0
    sell_streak = 0
    tdst_resistance: float | None = None
    tdst_support: float | None = None
    # 计数状态：方向 −1 买入 / +1 卖出 / 0 无；cd_level 为发起本轮计数的结构 TDST，用于取消判定
    cd_dir = 0
    cd_count = 0
    cd_bar8_close = 0.0
    cd_level = 0.0
    events: dict[str, float] = {}

    for i in range(t - window + 1, t + 1):
        events = {
            "buy_setup": 0.0,
            "sell_setup": 0.0,
            "setup_perfected": 0.0,
            "buy_countdown_13": 0.0,
            "sell_countdown_13": 0.0,
        }
        countdown_value: int | None = None
        close = closes[i]

        # ── 结构计数 ──
        buy_done = False
        sell_done = False
        if close < closes[i - _SETUP_LAG]:
            if buy_streak > 0:
                buy_done = buy_streak == _SETUP_LEN - 1
                buy_streak = min(buy_streak + 1, _SETUP_LEN)
            elif closes[i - 1] > closes[i - 1 - _SETUP_LAG]:
                buy_streak = 1
        else:
            buy_streak = 0
        if close > closes[i - _SETUP_LAG]:
            if sell_streak > 0:
                sell_done = sell_streak == _SETUP_LEN - 1
                sell_streak = min(sell_streak + 1, _SETUP_LEN)
            elif closes[i - 1] < closes[i - 1 - _SETUP_LAG]:
                sell_streak = 1
        else:
            sell_streak = 0

        # ── 结构完成：完美化、TDST、发起或重启计数 ──
        if buy_done:
            events["buy_setup"] = 1.0
            if min(lows[i - 1], lows[i]) <= min(lows[i - 3], lows[i - 2]):
                events["setup_perfected"] = -1.0
            tdst_resistance = max(highs[i - _SETUP_LEN + 1 : i + 1])
            cd_dir, cd_count, cd_level = -1, 0, tdst_resistance
        if sell_done:
            events["sell_setup"] = 1.0
            if max(highs[i - 1], highs[i]) >= max(highs[i - 3], highs[i - 2]):
                events["setup_perfected"] = 1.0
            tdst_support = min(lows[i - _SETUP_LEN + 1 : i + 1])
            cd_dir, cd_count, cd_level = 1, 0, tdst_support

        # ── 计数（结构完成当根即可计入） ──
        if cd_dir == -1:
            if close > cd_level:
                cd_dir, cd_count = 0, 0
            elif close <= lows[i - _COUNTDOWN_LAG]:
                if cd_count < _COUNTDOWN_LEN - 1:
                    cd_count += 1
                    if cd_count == _QUALIFIER_BAR:
                        cd_bar8_close = close
                elif lows[i] <= cd_bar8_close:
                    events["buy_countdown_13"] = 1.0
                    countdown_value = -_COUNTDOWN_LEN
                    cd_dir, cd_count = 0, 0
        elif cd_dir == 1:
            if close < cd_level:
                cd_dir, cd_count = 0, 0
            elif close >= highs[i - _COUNTDOWN_LAG]:
                if cd_count < _COUNTDOWN_LEN - 1:
                    cd_count += 1
                    if cd_count == _QUALIFIER_BAR:
                        cd_bar8_close = close
                elif highs[i] >= cd_bar8_close:
                    events["sell_countdown_13"] = 1.0
                    countdown_value = _COUNTDOWN_LEN
                    cd_dir, cd_count = 0, 0

    close_t = closes[t]
    return {
        "setup_count": float(-buy_streak if buy_streak > 0 else sell_streak),
        "countdown": float(countdown_value if countdown_value is not None else cd_dir * cd_count),
        **events,
        "tdst_support_distance_pct": (
            None if tdst_support is None else (close_t / tdst_support - 1.0) * 100.0
        ),
        "tdst_resistance_distance_pct": (
            None if tdst_resistance is None else (close_t / tdst_resistance - 1.0) * 100.0
        ),
    }
