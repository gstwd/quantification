"""日频市场指标的代码表（纯常量，数据管理、客户端、因子模板共用）。

指标代码 → (中文名, 单位, 分组)。分组决定由哪个上游接口拉取：

- ``cgb10y``：中国 10 年期与 2 年期国债收益率（AkShare，Tushare yc_cb 需要单独权限）；
- ``margin``：沪深两市融资融券汇总（Tushare margin，金额换算为亿元）；
- ``futures``：中金所股指期货主力连续合约收盘与对应主力合约剩余自然日（Tushare
  fut_daily 连续代码 + fut_mapping + fut_basic）；
- ``options``：中金所股指期权逐日认沽 / 认购成交量与持仓量之比（Tushare opt_daily + opt_basic）；
- ``money_market``：银行间资金面（Tushare shibor 隔夜 / 1 周 / 3 个月；AkShare repo_rate_hist
  存款类机构质押式回购 DR001 / DR007）；
- ``us_rates``：美国国债名义收益率 2 年 / 10 年（Tushare us_tycr）、10 年实际收益率
  （Tushare us_trycr）与联邦基金目标利率上限（FRED DFEDTARU）；
- ``fx``：离岸人民币与美元指数（Tushare fx_daily 的 FXCM 报价；美元指数按 ICE 公式由六个
  货币对合成）；
- ``overseas_equity``：标普 500、纳斯达克综合、纳斯达克中国金龙（AkShare 新浪美股指数）与
  VIX（CBOE 官方历史文件）；
- ``etf_flow``：一篮子宽基 ETF 按指数分组的单日净申购与份额市值（Tushare fund_share +
  fund_daily，亿元），作为国家队动向的市场级资金代理，篮子与口径见 ``etf_flow`` 模块。

海外分组（``OVERSEAS_GROUPS``）的原始日期是美国 / 纽约日期，收盘发生在北京时间夜间至凌晨。
入库前由服务层按 ``domain/market_data/overseas.py`` 对齐：A 股交易日 D 取原始日期严格早于 D
的最新一条，因此 ``market_indicator`` 的“交易日当日可见”对全部分组都成立。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

#: 股指期货品种 → (Tushare 连续代码, 对应现货指数)
FUTURES_PRODUCTS: dict[str, tuple[str, str]] = {
    "if": ("IF.CFX", "000300"),
    "ih": ("IH.CFX", "000016"),
    "ic": ("IC.CFX", "000905"),
    "im": ("IM.CFX", "000852"),
}

#: 股指期权品种 → Tushare opt_basic.opt_code（标的指数）
OPTION_PRODUCTS: dict[str, str] = {
    "io": "OP000300.SH",
    "mo": "OP000852.SH",
    "ho": "OP000016.SH",
}

#: 宽基 ETF 资金指标分组 → 中文名（篮子成员与计算见 ``domain/market_data/etf_flow``）
ETF_FLOW_BUCKETS: dict[str, str] = {
    "hs300": "沪深300",
    "sz50": "上证50",
    "zz500": "中证500",
    "zz1000": "中证1000",
    "kc50": "科创50",
    "cyb": "创业板",
    "a500": "中证A500",
}

#: 宽基 ETF 资金指标的合计分组代码
ETF_FLOW_TOTAL = "total"

#: 指标代码 → (中文名, 单位, 分组)
MARKET_INDICATORS: dict[str, tuple[str, str, str]] = {
    "cgb10y": ("中国10年期国债收益率", "%", "cgb10y"),
    "cgb2y": ("中国2年期国债收益率", "%", "cgb10y"),
    "margin_rzye": ("沪深融资余额", "亿元", "margin"),
    "margin_rzmre": ("沪深融资买入额", "亿元", "margin"),
    "margin_rqye": ("沪深融券余额", "亿元", "margin"),
    **{
        f"fut_{product}_close": (f"{product.upper()} 主力连续收盘", "点", "futures")
        for product in FUTURES_PRODUCTS
    },
    **{
        f"fut_{product}_dte": (f"{product.upper()} 主力合约剩余自然日", "天", "futures")
        for product in FUTURES_PRODUCTS
    },
    **{
        f"fut_{product}_basis": (f"{product.upper()} 基差（期货/现货 − 1）", "%", "futures")
        for product in FUTURES_PRODUCTS
    },
    **{
        f"fut_{product}_basis_ann": (f"{product.upper()} 年化基差", "%", "futures")
        for product in FUTURES_PRODUCTS
    },
    **{
        f"opt_{product}_pcr_vol": (f"{product.upper()} 期权认沽认购成交量比", "倍", "options")
        for product in OPTION_PRODUCTS
    },
    **{
        f"opt_{product}_pcr_oi": (f"{product.upper()} 期权认沽认购持仓量比", "倍", "options")
        for product in OPTION_PRODUCTS
    },
    "shibor_on": ("SHIBOR 隔夜", "%", "money_market"),
    "shibor_1w": ("SHIBOR 1周", "%", "money_market"),
    "shibor_3m": ("SHIBOR 3个月", "%", "money_market"),
    "dr001": ("DR001 存款类机构隔夜质押式回购", "%", "money_market"),
    "dr007": ("DR007 存款类机构7天质押式回购", "%", "money_market"),
    "us2y": ("美国2年期国债收益率", "%", "us_rates"),
    "us10y": ("美国10年期国债收益率", "%", "us_rates"),
    "us_real10y": ("美国10年期国债实际收益率", "%", "us_rates"),
    "us_fed_upper": ("美联储联邦基金目标利率上限", "%", "us_rates"),
    "usdcnh": ("美元兑离岸人民币", "元", "fx"),
    "dxy": ("美元指数（ICE 公式合成）", "点", "fx"),
    "spx": ("标普500指数", "点", "overseas_equity"),
    "ixic": ("纳斯达克综合指数", "点", "overseas_equity"),
    "hxc": ("纳斯达克中国金龙指数", "点", "overseas_equity"),
    "vix": ("VIX 波动率指数", "点", "overseas_equity"),
    "etf_flow_total": ("宽基 ETF 合计净申购", "亿元", "etf_flow"),
    "etf_mv_total": ("宽基 ETF 合计份额市值", "亿元", "etf_flow"),
    **{
        f"etf_flow_{bucket}": (f"{name} ETF 净申购", "亿元", "etf_flow")
        for bucket, name in ETF_FLOW_BUCKETS.items()
    },
    **{
        f"etf_mv_{bucket}": (f"{name} ETF 份额市值", "亿元", "etf_flow")
        for bucket, name in ETF_FLOW_BUCKETS.items()
    },
}

#: 分组 → 历史起点（回补 / 重建时从这里拉起；早于上市的部分上游返回空）
GROUP_EPOCH: dict[str, date] = {
    "cgb10y": date(2013, 1, 1),
    "margin": date(2013, 1, 1),
    "futures": date(2015, 4, 16),
    "options": date(2019, 12, 23),
    "money_market": date(2013, 1, 1),
    "us_rates": date(2013, 1, 1),
    "fx": date(2013, 1, 1),
    "overseas_equity": date(2013, 1, 1),
    "etf_flow": date(2015, 1, 1),
}

#: 原始日期为海外日期、入库前需对齐到 A 股可见交易日的分组
OVERSEAS_GROUPS: frozenset[str] = frozenset({"us_rates", "fx", "overseas_equity"})


@dataclass(frozen=True)
class MarketIndicatorPoint:
    """一条日频市场指标观测。

    Attributes:
        indicator_code: 指标代码（见 ``MARKET_INDICATORS``）。
        trade_date: 交易日。
        value: 数值。
        source: 数据来源。
    """

    indicator_code: str
    trade_date: date
    value: float
    source: str


def codes_of_group(group: str) -> list[str]:
    """返回某个分组下的全部指标代码。

    Args:
        group: 分组名。

    Returns:
        指标代码列表（按定义顺序）。
    """
    return [code for code, (_name, _unit, g) in MARKET_INDICATORS.items() if g == group]


#: 宏观指标（macro_indicator 表，按参考期入库）：代码 → (中文名, 单位)。
#: 月度 / 季度指标须同时在 ``factors/macro_period._MONTHLY_RELEASE_DAY`` 登记发布滞后。
MACRO_INDICATORS: dict[str, tuple[str, str]] = {
    "cpi": ("居民消费价格指数(CPI)同比", "%"),
    "ppi_yoy": ("工业生产者出厂价格指数(PPI)同比", "%"),
    "pmi": ("制造业采购经理指数(PMI)", "点"),
    "ip_yoy": ("规模以上工业增加值同比", "%"),
    "retail_yoy": ("社会消费品零售总额同比", "%"),
    "exports_yoy": ("出口金额同比（美元计）", "%"),
    "gdp_yoy": ("国内生产总值(GDP)累计同比", "%"),
    "lpr1y": ("贷款市场报价利率(LPR) 1年期", "%"),
    "lpr5y": ("贷款市场报价利率(LPR) 5年期", "%"),
    "m1_yoy": ("狭义货币(M1)同比", "%"),
    "m2_yoy": ("广义货币(M2)同比", "%"),
    "sf_stock": ("社会融资规模存量", "万亿元"),
    "sf_inc": ("社会融资规模增量", "亿元"),
    "new_loans": ("新增人民币贷款", "亿元"),
    "us_cpi_yoy": ("美国CPI同比", "%"),
    "us_core_cpi_yoy": ("美国核心CPI同比", "%"),
    "us_nfp": ("美国非农就业人数月变动", "万人"),
    "us_unemployment": ("美国失业率", "%"),
}

#: 宏观指标代码（因子层加载与数据管理分区枚举共用）
MACRO_INDICATOR_CODES: tuple[str, ...] = tuple(MACRO_INDICATORS)
