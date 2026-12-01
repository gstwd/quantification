"""估值类因子说明书：PE/PB 分位、滚动估值分位、ERP 与 ERP 分位、成分股估值汇总。"""

from __future__ import annotations

from quant_etf_api.factors.guides.base import FactorGuide, ParameterGuide

_VALUATION_CHART = (
    "PE（黄线）与 PB（青线）画在同一张图，当前模板对应的一条加粗：低于 20 处于低估区（浅绿带），"
    "高于 80 处于高估区（浅红带）。",
    "两条线同在低位说明盈利口径与净资产口径都显示便宜；背离时（如 PE 高、PB 低）多与盈利周期位置有关"
    "——盈利下滑期 PE 被动抬高，此时 PB 更可靠。",
)

_VALUATION_DRAWBACKS = (
    "低估可以更低：估值分位只说明相对历史便宜，不提供时点，价值陷阱期间会长期停在低位。",
    "仅主要宽基指数有估值数据覆盖，行业与主题指数无值。",
    "指数成分调整会改变估值中枢，历史分位的可比性随之下降。",
)

_RATE_SOURCE = ParameterGuide(
    meaning="无风险利率口径：lpr 为 1 年期 LPR（缺省），cgb10y 为 10 年期国债收益率。",
    tuning=(
        "10 年国债是学术上更常用的股债比较基准，对市场利率变化更敏感；LPR 调整频率低、序列更平滑。"
        "两者水平不同，切换口径后阈值需重新确定。"
    ),
)

GUIDES: dict[str, FactorGuide] = {
    "pe_percentile": FactorGuide(
        summary="指数 PE(TTM) 在自身全部估值历史中的百分位（0~100），越低越便宜。",
        formula="当日 PE(TTM) 在该指数估值历史（扩张窗口，2014-10 起）中的百分位排名。",
        usage=(
            "原值天然处于 0~100；分位越低越便宜，作为择时得分时通常配置 invert_percentile 变换（100 − 分位）。",
            "过滤：PE 分位 < 20 视为低估区、> 80 视为高估区，用于定投加减仓或回避高估。",
            "打分 / 排序：在有估值覆盖的宽基之间比较相对便宜程度。",
        ),
        chart_reading=_VALUATION_CHART,
        scenarios=("宽基指数的长期估值择时、定投节奏控制、股债配置比例调整。",),
        drawbacks=(
            *_VALUATION_DRAWBACKS,
            "扩张窗口下早期历史永远参与排名，估值中枢长期下移的指数分位会持续偏低。",
            "亏损或盈利剧烈波动时 PE 失真，周期行业占比高的指数更明显。",
        ),
    ),
    "pb_percentile": FactorGuide(
        summary="指数 PB 在自身全部估值历史中的百分位（0~100），越低越便宜。",
        formula="当日 PB 在该指数估值历史（扩张窗口，2014-10 起）中的百分位排名。",
        usage=(
            "用法同 PE 分位：< 20 低估、> 80 高估；择时得分通常配置 invert_percentile 变换。",
            "盈利波动大（周期、金融占比高）的指数优先参考 PB 分位。",
        ),
        chart_reading=_VALUATION_CHART,
        scenarios=("周期性较强、盈利不稳定的宽基指数估值判断；与 PE 分位交叉验证。",),
        drawbacks=(
            *_VALUATION_DRAWBACKS,
            "轻资产行业（科技、消费）PB 与价值关系弱，PB 分位参考价值有限。",
        ),
    ),
    "valuation_percentile": FactorGuide(
        summary="当日 PE / PB 在最近 N 个交易日估值中的滚动百分位（0~100），越低越便宜。",
        formula=(
            "从原始 PE/PB 现算最近 window 个交易日（含当日）的历史百分位；field=mean 取 PE 与 PB 分位的算术平均。"
            "当日无估值或样本不足 min_periods 时缺失；窗口覆盖全部历史时与 pe/pb_percentile 相同。"
        ),
        usage=(
            "与 PE / PB 分位相同的用法，但基准是固定长度的近期历史，能适应估值中枢的迁移。",
            "原值天然处于 0~100，择时得分通常配置 invert_percentile 变换（越便宜得分越高）。",
        ),
        parameters={
            "field": ParameterGuide(
                meaning="估值字段：pe=PE(TTM)，pb=PB，mean=PE 与 PB 滚动分位的平均。",
                tuning="盈利稳定的指数用 pe；周期性强的用 pb；不确定时 mean 可降低单一口径失真。",
            ),
            "window": ParameterGuide(
                meaning="滚动分位的历史窗口（交易日，约 250 日 / 年）。",
                tuning=(
                    "默认 1250（约 5 年，覆盖一轮完整牛熊）。调短（3 年）更适应近期中枢但容易「越跌越便宜」"
                    "的判断失效；调长到 3000 等同于全历史扩张分位。"
                ),
            ),
            "min_periods": ParameterGuide(
                meaning="出值所需的最少样本数（交易日），超过窗口时按窗口截断。",
                tuning="默认 250（约 1 年）。调大可避免样本太少时分位剧烈跳动，但历史前段会更晚出值。",
            ),
        },
        chart_reading=(
            "分位为当日 PE / PB 在最近 window 个交易日估值中的百分位（0~100），顶部 window、min_periods 参数照常生效。",
            *_VALUATION_CHART,
        ),
        scenarios=("估值中枢长期变化（如成分迁移、行业结构变化）的宽基估值择时。",),
        drawbacks=(
            *_VALUATION_DRAWBACKS,
            "窗口较短时，长期下跌会把估值中枢一路拉低，分位可能在下跌中并不显示「便宜」。",
        ),
    ),
    "erp": FactorGuide(
        summary="股权风险溢价：指数盈利收益率减去无风险利率，衡量股票相对债券的性价比。",
        formula="ERP = (1 / PE × 100) − 无风险利率（%）；PE 来自指数估值，利率取当日已公布的最新值。",
        usage=(
            "择时 / 过滤：ERP 越高股票相对债券越有吸引力；常看 ERP 处于自身历史均值 ±1σ 的位置。",
            "股债配置：ERP 高时提高权益仓位、低时降低。",
            "原值不在 0~100，用于择时综合分时配置 erp_score 变换（ERP > 5% 记 95 分，≤ 0 记 15 分），或改用 ERP 历史百分位。",
        ),
        parameters={"rate_source": _RATE_SOURCE},
        chart_reading=(
            "副图线为 ERP（%）；实线为查询区间内 ERP 均值，虚线为均值 ±1σ、±2σ。",
            "统计只基于当前查询区间，建议把起始日期拉长到 3~5 年再看位置。",
            "ERP 位于 +1σ 上方常被视为股票相对债券性价比较高的区域，−1σ 下方则相反。",
        ),
        scenarios=("宽基指数的中长期股债配置与熊市底部判断。",),
        drawbacks=(
            "依赖 PE，盈利剧烈变化时 ERP 失真；仅有估值覆盖的宽基可用。",
            "利率中枢长期下行时 ERP 会系统性抬高，绝对阈值需随时代调整。",
            "ERP 高位可以持续很久，不适合作为短线时点信号。",
        ),
    ),
    "erp_percentile": FactorGuide(
        summary="当前 ERP 在此前 2 年 ERP 分布中的百分位（0~100），越高越吸引人。",
        formula="ERP 分位 = 当日 ERP 在目标日前 2 年历史 ERP 中的百分位；历史各日使用当日已公布的无风险利率。",
        usage=(
            "原值天然处于 0~100，方向为正（越高越有吸引力），可直接作为择时得分，无需反转。",
            "过滤：ERP 分位 > 80 表示股票相对债券极具吸引力，常用于熊市超跌判断。",
        ),
        parameters={"rate_source": _RATE_SOURCE},
        chart_reading=(
            "方向与估值分位相反：分位越高表示股票相对债券越有吸引力（浅绿带），越低越不吸引（浅红带）。",
            "2 年窗口较短，分位在一轮下跌中会较快走到高位，再持续下跌时会维持在高位附近。",
        ),
        scenarios=("宽基指数熊市底部区域识别、股债轮动打分。",),
        drawbacks=(
            "2 年窗口无法覆盖完整牛熊周期，分位的「高 / 低」只是相对近两年而言。",
            "其余缺陷同 ERP：依赖 PE 质量、仅宽基可用。",
        ),
    ),
    "constituent_valuation": FactorGuide(
        summary="当日成分股 PE(TTM) / PB / 股息率的中位数或权重调和平均，为没有官方估值的指数补齐估值。",
        formula=(
            "取当日成分股估值字段：stat=median 为中位数，stat=harmonic 为按指数权重的调和平均"
            "（与指数整体估值同口径）；PE、PB 剔除非正值（亏损 / 净资产为负）。"
        ),
        usage=(
            "为行业 / 主题指数提供估值水平；配合 expr 的 ts_rank(x, 窗口) 得到自身历史分位后用于择时或过滤。",
            "打分 / 排序：dv_ttm（股息率）可用于红利风格的截面打分；PE / PB 绝对值跨行业比较意义有限。",
        ),
        parameters={
            "field": ParameterGuide(
                meaning="估值字段：pe_ttm、pb 或 dv_ttm（股息率，%）。",
                tuning="盈利稳定行业用 pe_ttm；金融、周期用 pb；红利策略用 dv_ttm（方向与 PE 相反，越高越便宜）。",
            ),
            "stat": ParameterGuide(
                meaning="汇总方式：median 中位数 / harmonic 权重调和平均。",
                tuning=(
                    "harmonic 与指数官方估值口径一致、反映权重股；median 不受权重和极端值影响，"
                    "反映「典型成分股」的估值。"
                ),
            ),
            "min_coverage": ParameterGuide(
                meaning="有值成分股的权重占比下限；低于该比例视为数据不全，当日不出值。",
                tuning="默认 0.8。亏损股多的行业剔除非正 PE 后覆盖率会下降，必要时可调低或改用 PB。",
            ),
        },
        chart_reading=(
            "时间序列为单分量折线，单位与所选字段一致（PE / PB 倍数，股息率 %）。",
            "建议拉长查询区间观察当前值在自身历史中的位置，或在 expr 中用 ts_rank 直接得到分位。",
        ),
        scenarios=("行业 / 主题指数的估值判断、红利风格筛选。",),
        drawbacks=(
            "剔除亏损股会让盈利恶化期的 PE 被低估（只剩盈利公司）。",
            "依赖个股每日指标的完整度，覆盖率不足时缺值。",
            "成分股变动会让估值序列出现与基本面无关的跳变。",
        ),
    ),
}
