"""量能与资金类因子说明书：量比、成交额量比、成交额波动、量价相关、价量共振、成分股换手与主力资金。"""

from __future__ import annotations

from quant_etf_api.factors.guides.base import WINDOW_TUNING, FactorGuide, ParameterGuide

_RATIO_PERIOD = ParameterGuide(
    meaning="作为基准的历史平均量能窗口（不含当日）。",
    tuning=(
        "默认 20。短基准（5 日）衡量相对最近一周是否放量，对连续放量不敏感；"
        "长基准（60 日以上）衡量相对长期常态的放量程度，量能趋势性抬升时会长期大于 1。"
    ),
)

_COVERAGE = ParameterGuide(
    meaning="有值成分股的权重占比下限；低于该比例视为数据不全，当日不出值。",
    tuning=(
        "默认 0.8。调高结果更可靠但缺失日更多；调低（如 0.5）覆盖更多日期，"
        "但少数成分股可能主导结果。成分股数量少或数据源缺口大的指数可适当调低。"
    ),
)


def _ratio_guide(name: str, chart_name: str) -> FactorGuide:
    """构建量比类说明书。"""
    return FactorGuide(
        summary=f"当日{name}相对此前 N 日平均{name}的倍数，衡量是否放量。",
        formula=f"量比 = 当日{name} / 此前 N 个交易日（不含当日）平均{name}；历史不足 N 日时为空。",
        usage=(
            "过滤 / 择时：突破信号配合量比 > 1.5~2 确认（放量突破更可靠）；量比极高也可能是情绪高潮。",
            "打分 / 排序：截面上衡量各指数资金关注度的边际变化。",
            "用于择时综合分时配置 volume_score 变换（量比 1.5~2 得分最高，过度放量反而降分）。",
        ),
        parameters={"period": _RATIO_PERIOD},
        chart_reading=(
            f"副图柱体为每日{chart_name}（按 K 线涨跌着色，左轴），黄线为量比（右轴），虚线为 1 和 2 基准。",
            "量比大于 1 为相对放量，小于 1 为相对缩量；量比上穿 2 记「放」标记。",
            "上涨放量、下跌缩量是健康的量价配合；上涨缩量或下跌放量则提示量价背离。",
        ),
        scenarios=("突破确认、异动发现、情绪高潮与冰点识别。",),
        drawbacks=(
            "节假日前后、指数成分调整、季末等时点量能会出现与趋势无关的异常。",
            "量比只说明放量，不说明方向，需要与价格涨跌结合判断。",
        ),
    )


GUIDES: dict[str, FactorGuide] = {
    "volume_ratio": _ratio_guide("成交量", "成交量"),
    "amount_ratio": _ratio_guide("成交额", "成交额"),
    "amount_volatility": FactorGuide(
        summary="成交额的变异系数取负，成交额越平稳取值越高，衡量资金参与的稳定性。",
        formula=(
            "成交额稳定度 = −Std(成交额, N) / Mean(成交额, N)；恒 ≤ 0，越接近 0 越平稳。"
            "成交额缺失或为 0 时为空（华西《行业有效量价因子与行业轮动》，标准差按均值标准化）。"
        ),
        usage=(
            "打分 / 排序：截面上偏好成交额稳定的行业（研究中为正向因子），已经过截面 IC 检验晋升。",
            "过滤：剔除成交额忽放忽缩、交易情绪剧烈的品种。",
            "不用于择时综合分。",
        ),
        parameters={
            "period": ParameterGuide(
                meaning="统计成交额均值与标准差的窗口。",
                tuning="默认 20（研报口径）。" + WINDOW_TUNING,
            ),
        },
        chart_reading=(
            "成交额稳定度恒为负值：越接近 0 表示成交额越平稳，越负表示忽放忽缩。",
            "副图柱体为每日成交额（左轴，按 K 线涨跌着色），黄线为因子值（右轴），虚线为查询区间内的"
            " 20% / 50% / 80% 分位。",
            "因子值骤降通常对应突发放量（事件、题材炒作），之后的回升代表交易回归常态。",
        ),
        scenarios=("行业轮动的截面打分，偏好资金稳定流入而非炒作驱动的行业。",),
        drawbacks=(
            "截面有效性来自研报样本，换市场阶段后可能衰减，需要持续跟踪 IC。",
            "放量上涨的启动期也会被视为「不稳定」而降分。",
        ),
    ),
    "price_volume_corr": FactorGuide(
        summary="收盘价与成交量相关系数取负，量价背离时取值高。",
        formula=(
            "量价相关 = −Corr(收盘价, 成交量, N)，取值 −1~1；成交量缺失或为 0 时为空"
            "（华西《行业有效量价因子与行业轮动》）。"
        ),
        usage=(
            "打分 / 排序：截面上偏好量价背离（放量下跌后的筹码交换、缩量上涨的惜售）的行业，研究中为正向因子。",
            "过滤：剔除量价高度同步（追涨杀跌明显）的品种。",
            "不用于择时综合分。",
        ),
        parameters={
            "period": ParameterGuide(
                meaning="计算相关系数的窗口。",
                tuning="默认 20（研报口径）。窗口太短（< 10）相关系数估计噪声大，太长则反应迟钝。",
            ),
        },
        chart_reading=(
            "副图为零轴柱状图，纵轴固定 −1~1。",
            "正值（绿柱）表示量价背离（放量下跌 / 缩量上涨）占主导，负值表示量价同向。",
        ),
        scenarios=("行业轮动截面打分。",),
        drawbacks=(
            "相关系数对极端放量日敏感，单日异常可显著改变取值。",
            "背离既可能是底部换手也可能是顶部出货，单独解读需谨慎。",
        ),
    ),
    "pv_resonance": FactorGuide(
        summary="价格动量与量能放大同时出现时的「共振」强度，超过按多空市场划分的阈值即为开仓条件。",
        formula=(
            "指标 = [HMA(收盘, bma) / HMA(收盘, bma) 的 lag 日前值] × [HMA(成交量, 5) / HMA(成交量, ama)]；"
            "MA(收盘, fast) > MA(收盘, slow) 视为多头市场除以 bull_threshold，否则除以 bear_threshold，"
            "得到共振比（华创《成交量的奥秘》）。"
        ),
        usage=(
            "过滤：条件写「共振比 > 1」作为开仓许可。",
            "择时：配合 resonance_score 变换（> 1 记 100 分，否则 0 分）。",
            "不参与截面打分 / 排序。",
        ),
        parameters={
            "bma_window": ParameterGuide(
                meaning="价格 HMA 的窗口，决定价格动量的时间尺度。",
                tuning="默认 50。调小更灵敏、信号更多；调大只响应中期趋势。",
            ),
            "ama_window": ParameterGuide(
                meaning="量能 HMA 的长窗口，作为「正常量能」基准。",
                tuning="默认 100。调大基准更稳、量能比更容易显著大于 1；调小则对持续放量更快「习惯化」。",
            ),
            "lag": ParameterGuide(
                meaning="价格动量比较的滞后天数（当前 HMA 对 lag 日前 HMA）。",
                tuning="默认 3。调大动量更平滑但更迟；调小更敏感。",
            ),
            "fast_window": ParameterGuide(
                meaning="划分多空市场的短均线周期。",
                tuning="默认 5。与 slow_window 共同决定当前使用哪个阈值。",
            ),
            "slow_window": ParameterGuide(
                meaning="划分多空市场的长均线周期。",
                tuning="默认 90。调大使市场状态判断更稳、切换更少。",
            ),
            "bull_threshold": ParameterGuide(
                meaning="多头市场下的开仓阈值。",
                tuning="默认 1.125。调低更容易开仓（信号更多），调高要求更强的价量共振。",
            ),
            "bear_threshold": ParameterGuide(
                meaning="空头市场下的开仓阈值。",
                tuning="默认 1.275，高于多头阈值，体现空头市场中更严格的入场要求。",
            ),
        },
        chart_reading=(
            "共振比 > 1 为开仓条件：主图上对应区间以浅绿背景标出，副图上穿 1 标「振」、跌破 1 标「退」。",
            "共振比远高于 1 说明价格动量与放量同时强烈；在 1 附近反复说明信号不稳定。",
        ),
        scenarios=("宽基 / 行业指数的趋势启动择时，要求「价涨量增」同时成立。",),
        drawbacks=(
            "参数多（7 个），研报参数组合存在过拟合风险，调参时应做样本外验证。",
            "阈值切换依赖均线判定，市场状态在临界附近时阈值会来回跳动。",
            "HMA 窗口较长，回望需求大，新指数需要较长时间才有值。",
        ),
    ),
    "constituent_turnover": FactorGuide(
        summary="成分股换手率按指数权重加权后的 N 日均值，衡量指数整体交易拥挤度。",
        formula=(
            "每日成分股换手率（%）按指数权重加权（成分缺权重时等权），再取 N 日均值；"
            "数据来自个股每日指标，覆盖率低于 min_coverage 时缺失。"
        ),
        usage=(
            "过滤 / 择时：换手率处于历史高位提示交易拥挤、情绪过热；低位提示冷清。",
            "打分 / 排序：截面上可作为拥挤度惩罚项；可用 expr 的 ts_rank 得到自身历史分位。",
        ),
        parameters={
            "field": ParameterGuide(
                meaning="换手率口径：turnover_rate_f 按自由流通股本，turnover_rate 按总股本。",
                tuning="默认自由流通口径，更贴近真实可交易筹码；限售股多的板块两者差异大。",
            ),
            "window": ParameterGuide(
                meaning="对加权换手率取均值的窗口。",
                tuning="默认 20。调小反映短期交易热度，调大衡量中期拥挤度。",
            ),
            "min_coverage": _COVERAGE,
        },
        chart_reading=(
            "副图柱体为每日成交额（左轴，按 K 线涨跌着色），黄线为成分股换手率（右轴，%），"
            "虚线为查询区间内的 20% / 50% / 80% 分位。",
            "换手率冲到区间高位常与阶段顶部或剧烈换手相伴；在低位长期徘徊则是关注度低的冷清期。",
        ),
        scenarios=("行业拥挤度监控、情绪过热过滤。",),
        drawbacks=(
            "依赖个股数据完整度，成分股数据缺失时会出现空值。",
            "不同指数换手率常态水平差异大，绝对值比较需谨慎，更适合看自身历史分位。",
        ),
    ),
    "constituent_mainflow": FactorGuide(
        summary="N 日内成分股大单与特大单净买入额占全部买入额的比例，衡量主力资金方向。",
        formula=(
            "主力净流入占比 = N 日成分股（大单 + 特大单）净买入额之和 / 全部买入额之和 × 100（%）；"
            "正值为主力净流入。"
        ),
        usage=(
            "打分 / 排序：截面上偏好主力资金净流入的指数。",
            "过滤 / 择时：持续净流出时回避或降低仓位。",
        ),
        parameters={
            "window": ParameterGuide(
                meaning="累计资金流向的交易日数。",
                tuning="默认 5。单日资金流噪声大，累计 5~20 日更稳定；窗口越长越反映中期资金趋势。",
            ),
            "min_coverage": _COVERAGE,
        },
        chart_reading=(
            "时间序列为单分量折线，0 轴上方为主力净流入、下方为净流出。",
            "价格上涨而主力占比持续为负，说明上涨主要由中小单推动，持续性存疑。",
        ),
        scenarios=("行业 / 主题指数的资金面打分与短期资金异动观察。",),
        drawbacks=(
            "大单 / 小单按成交金额划分，并不等于真实的机构行为，拆单交易会让统计失真。",
            "资金流数据为数据商估算口径，不同来源差异较大。",
        ),
    ),
}
