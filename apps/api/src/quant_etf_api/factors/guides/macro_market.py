"""宏观与市场指标类因子说明书：PMI 动量、宏观指标序列、日频市场指标序列。"""

from __future__ import annotations

from quant_etf_api.factors.guides.base import FactorGuide, ParameterGuide

_MODE = ParameterGuide(
    meaning="取值方式：level 当前值（日频为窗口均值）/ change 与回看期的差值 / pct_change 变化率（%）。",
    tuning=(
        "看绝对水平（如 PMI 是否 > 50、利率高低）用 level；看边际变化（拐点）用 change；"
        "存量类指标（社融存量、两融余额）看增速用 pct_change。宏观拐点往往比水平更能领先市场。"
    ),
)

GUIDES: dict[str, FactorGuide] = {
    "pmi_momentum": FactorGuide(
        summary="制造业 PMI 相对约 N 个月前的变化，衡量经济景气的边际改善或恶化。",
        formula=(
            "PMI 动量 = 截止当日已公布的最新制造业 PMI − 约 N 个月前的 PMI；"
            "参考月 PMI 次月 1 日起可见，避免使用未来数据。"
        ),
        usage=(
            "择时 / 过滤：PMI 动量 > 0 表示景气改善，可作为提高权益仓位或偏好周期风格的条件。",
            "市场级信号：对所有指数取值相同，适合宏观择时；截面打分 / 排序时没有区分度。",
            "原值不在 0~100，用于择时综合分时需要配置变换函数（如 linear(-3,3)）。",
        ),
        parameters={
            "months": ParameterGuide(
                meaning="比较的回看月数。",
                tuning=(
                    "默认 3（季度变化）。1 个月环比受季节性干扰大；3~6 个月更能体现景气趋势；"
                    "12 个月为同比，可消除季节性但更迟。"
                ),
            ),
        },
        chart_reading=(
            "时间序列为单分量折线，月内取值不变，公布新数据后跳到新台阶。",
            "0 轴上方为景气改善、下方为恶化；由负转正的拐点比绝对数值更值得关注。",
        ),
        scenarios=("宏观景气择时、周期 / 防御风格切换。",),
        drawbacks=(
            "月频数据，信号更新慢；同一个月内对行情变化没有反应。",
            "PMI 有季节性（春节等），短回看期的差值噪声大。",
            "经济景气与股市并非同步，市场往往提前反应。",
        ),
    ),
    "macro_series": FactorGuide(
        summary="截止当日已公布的中美宏观指标（通胀、增长、货币信用、利率、美国就业与通胀）的水平或变化。",
        formula=(
            "取截止当日已公布的最新一期数据（level），或相对约 months 个月前一期的差值（change）/"
            " 变化率（pct_change）。月度指标按发布滞后可见：PMI 次月 1 日；CPI/PPI 次月 15 日；"
            "M1/M2/社融/新增贷款/工业增加值/社零/出口/季度 GDP 次月 20 日（出口 1 月随 2 月）；"
            "美国非农与失业率次月 12 日、美国 CPI 次月 17 日，政府停摆推迟的期次按实际发布日次日可见。"
        ),
        usage=(
            "择时 / 过滤：如 M1 同比回升（code=m1_yoy, mode=change）视为流动性改善；"
            "社融存量同比用 code=sf_stock、mode=pct_change、months=12。",
            "市场级因子，对所有指数取值相同，只用于择时与过滤。",
            "用于择时综合分时需要配置变换函数（如 linear(lo,hi) 把常见区间映射到 0~100）。",
        ),
        parameters={
            "code": ParameterGuide(
                meaning=(
                    "宏观指标代码。国内：cpi / ppi_yoy 通胀；pmi / ip_yoy（工业增加值）/ retail_yoy（社零）/"
                    " exports_yoy（出口）/ gdp_yoy（季度累计）景气；m1_yoy / m2_yoy 货币；sf_stock（社融存量）/"
                    " sf_inc（社融增量）/ new_loans（新增人民币贷款）信用；lpr1y / lpr5y 利率。"
                    "美国：us_cpi_yoy / us_core_cpi_yoy 通胀；us_nfp（非农月变动，万人）/ us_unemployment 就业。"
                ),
                tuning=(
                    "流动性看 m1_yoy、m2_yoy、M1−M2 剪刀差（可用 expr 组合）；信用看 sf_stock 同比与 new_loans；"
                    "景气看 pmi、ip_yoy；通胀看 cpi、ppi_yoy（PPI−CPI 剪刀差刻画上下游利润分配）；"
                    "利率看 lpr1y / lpr5y；海外紧缩压力看美国通胀与就业。"
                    "社融增量、新增贷款季节性强（年初高、季末高），宜用 months=12 的同比口径。"
                ),
            ),
            "mode": _MODE,
            "months": ParameterGuide(
                meaning="change / pct_change 的回看月数（level 模式下不起作用）。",
                tuning="3 个月看季度边际变化，12 个月看同比；回看越短越灵敏、越容易受单月扰动影响。",
            ),
        },
        chart_reading=(
            "时间序列为单分量折线，呈月度台阶：发布日才跳到新值，之前保持上一期。",
            "台阶出现的日期是数据公布日而不是统计月份，这正是回测中避免未来数据的口径。",
        ),
        scenarios=("流动性、信用、通胀与利率环境的宏观择时。",),
        drawbacks=(
            "数据月频且滞后发布，对短期行情没有指导意义。",
            "社融等指标统计口径历史上多次调整，长周期的水平值可比性有限，变化率口径相对更稳健。",
            "美国数据取 FRED 当前（含修订）值，非农等修订较大的指标与首发值存在差异，回测略偏乐观。",
            "工业增加值、社零 1-2 月合并发布，1 月无值；季度 GDP 一年只有 4 个观测。",
            "宏观与股市的领先滞后关系不稳定，单一指标择时容易失效。",
        ),
    ),
    "market_series": FactorGuide(
        summary=(
            "日频市场指标（国债与资金利率、两融、股指期货基差、股指期权 PCR、美债、汇率、美股与 VIX）"
            "的均值或变化，刻画市场情绪、资金面与海外环境。"
        ),
        formula=(
            "level 为近 window 个交易日均值，change / pct_change 为相对 window 个交易日前的差值 / 变化率；"
            "最新观测超过 15 天未更新视为缺失。"
        ),
        usage=(
            "择时 / 过滤：如两融余额增速转正视为杠杆资金入场；期货年化基差深度贴水提示悲观情绪；"
            "期权认沽认购比（PCR）高位提示避险情绪浓厚。",
            "市场级因子，对所有指数取值相同，只用于择时与过滤；用于择时综合分时需要配置变换函数。",
        ),
        parameters={
            "code": ParameterGuide(
                meaning=(
                    "指标代码：cgb10y 10 年国债收益率；margin_rzye / rzmre / rqye 融资余额 / 融资买入额 / 融券余额；"
                    "fut_{if,ih,ic,im}_close / dte / basis / basis_ann 期货主力收盘、剩余天数、基差、年化基差；"
                    "opt_{io,mo,ho}_pcr_vol / pcr_oi 期权成交量 / 持仓量认沽认购比；cgb2y 2 年国债；"
                    "shibor_on / 1w / 3m、dr001 / dr007 资金面利率；us2y / us10y / us_real10y 美债名义与"
                    "实际收益率；us_fed_upper 联邦基金目标利率上限；usdcnh 离岸人民币；dxy 美元指数；"
                    "spx / ixic / hxc 标普 500 / 纳指 / 中国金龙；vix 波动率指数；"
                    "etf_flow_{total,hs300,sz50,zz500,zz1000,kc50,cyb,a500} 宽基 ETF 净申购（亿元，"
                    "国家队动向代理）与 etf_mv_* 份额市值。"
                ),
                tuning=(
                    "情绪看 PCR 与基差，杠杆资金看两融，无风险利率看 cgb10y，短端资金面看 dr007。"
                    "基差建议用年化口径 basis_ann，可消除临近交割日基差自然收敛的影响。"
                    "海外看 us10y / us_real10y 变化与 usdcnh 变化率；中美利差可用 expr 组合 cgb10y − us10y；"
                    "海外指标在 A 股交易日上取前一晚的收盘，美国休市日沿用前值。"
                ),
            ),
            "mode": _MODE,
            "window": ParameterGuide(
                meaning="level 模式的均值窗口，或 change / pct_change 的回看交易日数。",
                tuning="默认 20。日频情绪指标噪声较大，5~20 日平滑较常用；看趋势性变化用 60 日以上。",
            ),
        },
        chart_reading=(
            "时间序列为单分量折线，单位随指标不同（%、亿元、点、倍）。",
            "情绪类指标（PCR、基差）更适合看相对自身历史的极端位置，而不是绝对数值。",
        ),
        scenarios=("市场情绪、杠杆资金与利率环境的择时与风控。",),
        drawbacks=(
            "数据起点不一：期货 2015-04 起、期权 2019-12 起，IM / MO 2022 年起，DR 2017-05 起，"
            "金龙指数 2019-05 起，早期回测无值。",
            "期货基差受分红季节性影响（每年 5~8 月贴水加深），解读时需扣除季节因素。",
            "两融余额等存量指标长期增长，level 口径不可跨年代直接比较。",
        ),
    ),
}
