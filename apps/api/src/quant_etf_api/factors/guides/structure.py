"""技术结构类因子说明书：趋势线、水平支撑阻挡、形态事件、趋势环境、整数关口。"""

from __future__ import annotations

from quant_etf_api.factors.guides.base import FactorGuide, ParameterGuide

_WINDOW = ParameterGuide(
    meaning="识别结构所用的固定尾部窗口（交易日），只在窗口内寻找摆动点。",
    tuning=(
        "窗口越长，识别出的结构级别越大、越稳定，但会包含已经失去意义的老结构；"
        "越短越关注近期结构。120 日约半年，250 日约一年。"
    ),
)
_SWING_SPAN = ParameterGuide(
    meaning="摆动点的左右跨度：某日最高 / 最低价需高于 / 低于左右各 span 个交易日才算摆动高 / 低点。",
    tuning=(
        "默认 5。调大只保留更显著的转折点、结构级别更高，但摆动点要等右侧 span 日走完才确认，"
        "滞后也越大；调小摆动点更多、结构更琐碎。"
    ),
)
_BREAK_PCT = ParameterGuide(
    meaning="判定收盘破位 / 有效穿越所需超过的幅度（%）。",
    tuning="默认 2.0。调小更早确认破位但假破位更多；调大要求更明确的穿越，确认更晚。可参考品种日常波动幅度设置。",
)
_STRUCTURE_DRAWBACKS = (
    "摆动点需要右侧 swing_span 个交易日才能确认，结构识别天然滞后。",
    "几何结构依赖参数，同一段行情在不同参数下可能得到完全不同的线与区域，需要避免对单一指数反复调参。",
    "是对人工画线的程序化近似，与主观判断不一定一致。",
)

GUIDES: dict[str, FactorGuide] = {
    "trendline": FactorGuide(
        summary="由已确认摆动点连成的上升 / 下降趋势线（对数价格）的几何状态。",
        formula=(
            "在固定窗口内取已确认的摆动低点（up）或高点（down），以对数价格连线；"
            "按 output 输出日均斜率%、收盘距线%、触点数、距最近触点日数、是否有效（触点数 ≥ min_touches）"
            "或是否破位（收盘越线超过 break_pct）。"
        ),
        usage=(
            "择时 / 过滤：上升趋势线有效且未破位（valid=1 且 broken=0）时持有，破位离场。",
            "distance_pct 接近 0 说明价格回踩到趋势线附近，可配合其他信号观察支撑是否有效。",
            "依赖单个指数自身的价格几何，适用位置为择时与过滤。",
        ),
        parameters={
            "direction": ParameterGuide(
                meaning="方向：up 连接摆动低点（上升支撑线），down 连接摆动高点（下降压力线）。",
                tuning="上涨行情看 up 线的支撑与破位，下跌行情看 down 线的压制与突破。",
            ),
            "window": _WINDOW,
            "swing_span": _SWING_SPAN,
            "tolerance_pct": ParameterGuide(
                meaning="价格距线多近算「触线」，以及允许的越线容差（%）。",
                tuning="默认 1.0。调大更容易累积触点、更早判为有效；过大会把明显偏离也算触线。",
            ),
            "break_pct": _BREAK_PCT,
            "min_touches": ParameterGuide(
                meaning="趋势线有效所需的触点数（含两个锚点）。",
                tuning="默认 3。两点总能连成一条线，第三个触点才验证了趋势线；调高更可靠但有效线更少。",
            ),
            "output": ParameterGuide(
                meaning=(
                    "输出分量：slope_pct_per_day 日均斜率% / distance_pct 收盘距线% / touch_count 触点数 / "
                    "bars_since_touch 距最近触点日数 / valid 是否有效 / broken 是否破位。"
                ),
                tuning="条件判断用 valid、broken（0/1）；衡量位置用 distance_pct；衡量趋势陡峭程度用 slope_pct_per_day。",
            ),
        },
        chart_reading=(
            "时间序列为所选 output 的单分量折线；valid / broken 为 0/1 台阶。",
            "趋势线本身可在指数详情页 K 线的「技术结构」叠加中查看，便于核对线画得是否合理。",
            "distance_pct 由正值逐步收窄到 0 附近再反弹，即一次「回踩趋势线获得支撑」。",
        ),
        scenarios=("趋势跟踪中的持有 / 离场判断，经典画线交易的程序化。",),
        drawbacks=_STRUCTURE_DRAWBACKS,
    ),
    "price_level": FactorGuide(
        summary="摆动高低点按价格聚类得到的水平支撑 / 阻挡区域，以及价格相对它们的状态。",
        formula=(
            "窗口内摆动高低点按 tolerance_pct 聚类成水平区域；按 output 输出距最近支撑%、距最近阻挡%、"
            "支撑 / 阻挡触达次数、最近穿越区域的穿越幅度%，或角色状态（+1 阻挡转支撑，−1 支撑转阻挡，0 无）。"
        ),
        usage=(
            "择时 / 过滤：resistance_distance_pct 很小说明临近阻挡，追涨风险较大；support_distance_pct 小说明靠近支撑。",
            "role_state = +1 表示突破阻挡后回踩确认为支撑，常被视为突破有效的信号。",
            "触达次数越多的区域越被市场认可。",
        ),
        parameters={
            "window": _WINDOW,
            "swing_span": _SWING_SPAN,
            "tolerance_pct": ParameterGuide(
                meaning="摆动点聚类成同一区域的价格容差，以及触达判定容差（%）。",
                tuning="默认 1.5。调大区域更宽、数量更少、触达次数更多；调小区域更精细但更分散。",
            ),
            "break_pct": _BREAK_PCT,
            "output": ParameterGuide(
                meaning=(
                    "输出分量：support_distance_pct / resistance_distance_pct / support_touches / "
                    "resistance_touches / breakout_distance_pct / role_state。"
                ),
                tuning="判断上方空间选阻挡距离，判断下方保护选支撑距离，判断突破质量选 role_state 或 breakout_distance_pct。",
            ),
        },
        chart_reading=(
            "时间序列为所选 output 的单分量折线；水平区域本身可在指数详情页 K 线的「技术结构」叠加中查看。",
            "距离类输出突然跳变通常是最近的区域被穿越、改由下一个区域接替。",
        ),
        scenarios=("区间震荡行情的上下沿判断、突破后的回踩确认。",),
        drawbacks=(
            *_STRUCTURE_DRAWBACKS,
            "窗口内没有形成对应区域时不出值（例如持续创新高时上方没有阻挡）。",
        ),
    ),
    "pattern_event": FactorGuide(
        summary="有顺序的形态事件链（回踩站稳、突破回踩、跌破收回、双顶 / 双底确认）的 0/1 状态。",
        formula=(
            "在窗口内识别趋势线与水平区域，按事件顺序判定形态是否完成；确认当日置 1 并保持 event_window"
            " 个交易日，形态失效即归 0。"
        ),
        usage=(
            "择时 / 过滤：条件写「事件 = 1」作为入场许可，如 breakout_retest_hold = 1 代表突破后回踩不破。",
            "double_top_confirmed = 1 可作为离场或回避条件。",
            "多个事件实例可在策略中组合，例如突破回踩站稳且趋势强度为正。",
        ),
        parameters={
            "window": _WINDOW,
            "swing_span": _SWING_SPAN,
            "tolerance_pct": ParameterGuide(
                meaning="回踩、等高（双顶 / 双底两个高低点的相近程度）与触达的容差（%）。",
                tuning="默认 1.5。调大形态更容易被识别、事件更多但质量下降；调小只识别标准形态。",
            ),
            "break_pct": _BREAK_PCT,
            "event_window": ParameterGuide(
                meaning="事件确认后状态保持为 1 的交易日数。",
                tuning="默认 10。调大让事件信号持续更久、便于与其他慢信号组合；调小只在确认后短期内有效。",
            ),
            "output": ParameterGuide(
                meaning=(
                    "事件类型：pullback_hold 趋势线回踩站稳 / breakout_retest_hold 突破回踩站稳 / "
                    "support_break_reclaim 跌破收回 / double_top_confirmed 双顶确认 / double_bottom_confirmed 双底确认。"
                ),
                tuning="偏多入场选前三类或双底，风险回避选双顶。",
            ),
        },
        chart_reading=(
            "五类形态事件各取一次 0/1 状态，状态由 0 变 1 的当日在 K 线上标出：回=趋势线回踩站稳、"
            "突=突破回踩站稳、收=跌破收回、底=双底确认、顶=双顶确认。",
            "事件确认后状态保持 event_window 个交易日，失效即归 0；窗口、摆动跨度、容差等参数取顶部设置。",
            "趋势线与水平区域本身可在指数详情页 K 线的「技术结构」叠加中查看。",
        ),
        scenarios=("形态交易的程序化：突破确认、底部 / 顶部形态识别。",),
        drawbacks=(
            *_STRUCTURE_DRAWBACKS,
            "事件发生频率低，样本少，回测统计意义有限。",
            "形态确认时价格往往已离开最佳位置。",
        ),
    ),
    "trend_regime": FactorGuide(
        summary="判断当前处于趋势还是横盘环境：带符号效率比衡量趋势强度，1 − R² 衡量横盘强度。",
        formula=(
            "趋势强度 = 窗口净变动 / 逐日变动绝对值之和（−1~1）；横盘强度 = 1 − R²（对数价格对时间 OLS，0~1）；"
            "smooth_period > 1 时先对收盘价做 EMA 平滑。"
        ),
        usage=(
            "环境开关：趋势强度绝对值高时启用趋势类信号（均线、突破），横盘强度高时启用震荡类信号（RSI、KDJ）或降低仓位。",
            "择时 / 过滤：如 trend_strength > 0.3 作为趋势跟踪的前置条件，过滤震荡市的假信号。",
        ),
        parameters={
            "period": ParameterGuide(
                meaning="衡量趋势 / 横盘的回望窗口。",
                tuning="默认 60。短窗口（20）判断短期是否走得「直」，长窗口（120 以上）判断中长期环境。",
            ),
            "smooth_period": ParameterGuide(
                meaning="计算前对收盘价做 EMA 平滑的周期，1 表示不平滑。",
                tuning="调大可剔除日间噪声，使效率比更高、更稳定，但会延迟对环境转换的识别。",
            ),
            "output": ParameterGuide(
                meaning="输出：trend_strength 趋势强度（带符号）/ range_strength 横盘强度。",
                tuning="需要方向信息选 trend_strength；只判断是否震荡选 range_strength。",
            ),
        },
        chart_reading=(
            "趋势强度：绿柱向上为上行、红柱向下为下行，绝对值越大走势越「直」。",
            "横盘强度越接近 1 越像无方向的横盘震荡。",
            "描述中的强弱分档（|趋势强度| ≥ 0.5 强、0.2~0.5 中、< 0.2 弱；横盘强度 ≥ 0.7 明显横盘）仅为阅读参考。",
        ),
        scenarios=("策略的市场环境识别：在趋势与震荡策略之间切换或调节仓位。",),
        drawbacks=(
            "滞后于环境变化：趋势形成一段后效率比才会升高。",
            "单一窗口的判断对窗口长度敏感，同一时点不同窗口可能结论相反。",
        ),
    ),
    "round_number_distance": FactorGuide(
        summary="收盘价相对最近整数关口（如 3000、3100 点）的有符号百分比距离。",
        formula="最近关口 = round(收盘 / step) × step；距离 = (收盘 / 最近关口 − 1) × 100（%）。",
        usage=(
            "过滤 / 择时：距离接近 0 说明价格贴近心理关口，突破或受阻的概率被市场关注。",
            "多用于描述与辅助判断，单独作为交易信号的依据较弱。",
        ),
        parameters={
            "step": ParameterGuide(
                meaning="整数关口的步长（指数点）。",
                tuning=(
                    "按指数点位量级选择：上证 3000 点级别用 100；深成指万点级别用 500 或 1000；"
                    "千点级指数用 50。步长太小关口过密，失去心理意义。"
                ),
            ),
        },
        chart_reading=(
            "主图黄线为每日的最近关口（四舍五入），关口切换时呈台阶状。",
            "关口距离：绿柱表示收在关口上方，红柱表示收在关口下方，柱越短越贴近关口。",
        ),
        scenarios=("宽基指数的心理关口观察（如上证 3000 点保卫战）。",),
        drawbacks=(
            "整数关口的心理效应缺乏稳定的统计证据。",
            "步长需按指数点位手工设置，不同指数不可共用同一参数。",
        ),
    ),
    "td_sequential": FactorGuide(
        summary=(
            "DeMark TD 序列原版口径：结构计数 9 提示单边走势可能衰竭，计数 13 提示更强的衰竭信号，"
            "TDST 给出结构对应的支撑 / 阻力位。同花顺「神奇九转」只是其中的结构计数部分。"
        ),
        formula=(
            "结构：买入方向收盘 < 4 根前收盘连续计数，第 1 根须满足翻转（前一根收盘 > 其 4 根前收盘），"
            "中断归零，到 9 完成；完美化 = 第 8、9 根最低价较小值 ≤ 第 6、7 根最低价较小值；"
            "TDST 阻力 = 买入结构 9 根内最高价。计数：自第 9 根起统计收盘 ≤ 2 根前最低价的 K 线"
            "（不要求连续），第 13 根还须最低价 ≤ 第 8 个计数 K 线收盘价，否则延后；"
            "反向结构完成或收盘越过 TDST 时取消，同向新结构完成时重新计数。卖出方向镜像。"
        ),
        usage=(
            "择时：buy_setup / buy_countdown_13 = 1 作为下跌衰竭的观察或分批入场条件，"
            "sell_setup / sell_countdown_13 = 1 作为上涨衰竭的减仓条件。",
            "过滤：setup_count ≤ -7 等表示连续下跌已较充分；与趋势环境、TDST 距离组合，"
            "收盘越过 TDST 阻力（tdst_resistance_distance_pct > 0）说明下跌结构已被否定。",
        ),
        parameters={
            "window": ParameterGuide(
                meaning="状态回放窗口：只从以目标日结尾的这段 K 线开始推演结构与计数。",
                tuning=(
                    "默认 120，可覆盖绝大多数 9 + 13 完整周期；窗口越长越接近不限历史的结果，"
                    "计算量随之增加。窗口过短会截断尚未完成的计数。"
                ),
            ),
            "output": ParameterGuide(
                meaning=(
                    "输出分量：setup_count 结构计数（负为买入）、countdown 计数（负为买入）、"
                    "buy_setup / sell_setup 结构完成当日、setup_perfected 完美化（±1）、"
                    "buy_countdown_13 / sell_countdown_13 计数 13 当日、"
                    "tdst_support_distance_pct / tdst_resistance_distance_pct 收盘距 TDST（%）。"
                ),
                tuning="事件型规则选 0/1 分量；需要「走到第几根」的连续量选 setup_count 或 countdown。",
            ),
        },
        chart_reading=(
            "副图柱为结构计数：向下为买入结构（下跌计数），向上为卖出结构（上涨计数），±9 为完成；"
            "折线为计数 13 的进度，负为买入计数、正为卖出计数。",
            "主图在买入 / 卖出结构完成当日标「9」，计数 13 成立当日标「13」。",
            "结构完成当日为 1 的事件只持续一天；同向条件继续成立时计数停在 ±9，中断后才重新开始。",
        ),
        scenarios=(
            "震荡市中识别短期超买超卖与反转点。",
            "与神奇九转对照研究：比较只看 9 与加上完美化、TDST、13 后的信号质量。",
        ),
        drawbacks=(
            "强趋势中会反复出现 9 甚至 13 而价格继续单边运行，逆势使用容易失效。",
            "状态只在固定窗口内回放，窗口之前开始的结构或计数不会被继承。",
            "同向新结构完成时直接重启计数，没有实现原版按两段结构振幅比较的 recycle 规则。",
            "事件发生频率有限，单一指数的样本较少。",
        ),
    ),
}
