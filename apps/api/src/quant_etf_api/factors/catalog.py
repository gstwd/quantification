"""因子模板注册表与实例解析。

注册表集中登记全部内置模板（``build_default_templates``），并负责把策略配置里的
因子引用解析成可执行实例：

1. 引用名出现在策略的 ``factor_aliases`` 中 → 使用其中声明的模板与参数；
2. 否则引用名本身是已注册模板 ID → 使用该模板的默认参数；
3. 否则解析失败，配置校验期即快速失败。

解析结果 ``FactorInstance`` 是「一次具体计算」的身份：实例 ID、模板、规范化参数
与计算器。引擎层与因子查询层以实例 ID 作为 ``asset_factors`` 的键，因此计算语义
完全由模板与参数决定，与实例叫什么名字无关。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from quant_etf_api.factors.base import (
    USAGE_FILTER,
    USAGE_RANK,
    USAGE_SCORE,
    USAGE_TIMING,
    VALUE_SHAPE_MARKET,
    FactorComputer,
    period_lookback_days,
)
from quant_etf_api.factors.templates import (
    PARAM_TYPE_TEXT,
    FactorTemplate,
    ParameterSpec,
    build_template,
)

# ── 可调参模板的参数声明 ────────────────────────────────────────────────
# 单周期窗口统一走「交易日周期」口径，交易日 → 自然日的折算系数见
# base.period_lookback_days。
_SMA_PERIOD = ParameterSpec("integer", 2, 250, 20, "均线周期（交易日）")
_RETURN_PERIOD = ParameterSpec("integer", 1, 250, 20, "收益回望交易日数")
_RETURN_STD_PERIOD = ParameterSpec("integer", 2, 250, 20, "收益率标准差窗口（交易日）")
_RSI_PERIOD = ParameterSpec("integer", 2, 100, 14, "RSI 周期（交易日）")
_MACD_FAST = ParameterSpec("integer", 2, 60, 12, "MACD 快线 EMA 周期")
_MACD_SLOW = ParameterSpec("integer", 3, 120, 26, "MACD 慢线 EMA 周期")
_MACD_SIGNAL = ParameterSpec("integer", 2, 60, 9, "MACD DEA 平滑周期")
_MACD_OUTPUT = ParameterSpec(
    "choice",
    None,
    None,
    "hist",
    "MACD 输出：dif / dea / hist",
    choices=("dif", "dea", "hist"),
)
_KDJ_PERIOD = ParameterSpec("integer", 2, 100, 9, "KDJ RSV 高低点窗口")
_KDJ_K_SMOOTH = ParameterSpec("integer", 2, 20, 3, "K 值平滑周期")
_KDJ_D_SMOOTH = ParameterSpec("integer", 2, 20, 3, "D 值平滑周期")
_KDJ_OUTPUT = ParameterSpec(
    "choice",
    None,
    None,
    "j",
    "KDJ 输出：k / d / j",
    choices=("k", "d", "j"),
)
_ATR_PERIOD = ParameterSpec("integer", 2, 100, 14, "ATR 周期（交易日）")
_VOLATILITY_PERIOD = ParameterSpec("integer", 2, 250, 20, "年化波动率窗口（交易日）")
_VOLUME_RATIO_PERIOD = ParameterSpec("integer", 2, 250, 20, "成交量量比窗口（交易日）")
_AMOUNT_RATIO_PERIOD = ParameterSpec("integer", 2, 250, 20, "成交额量比窗口（交易日）")
_HIGH_LOW_PERIOD = ParameterSpec("integer", 2, 250, 63, "区间宽度窗口（交易日）")
_DONCHIAN_PERIOD = ParameterSpec("integer", 2, 250, 20, "通道回望周期（交易日）")
_DRAWDOWN_PERIOD = ParameterSpec("integer", 2, 250, 60, "回撤回望窗口（交易日）")
_MA_DEVIATION_PERIOD = ParameterSpec("integer", 2, 250, 60, "乖离率均线周期（交易日）")
_POSITION_IR_PERIOD = ParameterSpec(
    "integer", 25, 250, 60, "日内位置窗口（交易日，须大于有效样本门槛 20）"
)
_DAYS_BEYOND_PERIOD = ParameterSpec("integer", 2, 250, 21, "均值±标准差统计窗口（交易日）")
_BREADTH_PERIOD = ParameterSpec("integer", 2, 250, 20, "市场宽度均线周期（交易日）")
_SHARPE_PERIOD = ParameterSpec("integer", 2, 250, 60, "收益回望窗口（交易日）")
_SHARPE_VOL_PERIOD = ParameterSpec("integer", 2, 250, 20, "年化波动率窗口（交易日）")
_LOW_AMPLITUDE_PERIOD = ParameterSpec("integer", 2, 250, 160, "振幅排序窗口（交易日）")
_LOW_AMPLITUDE_RATIO = ParameterSpec("number", 0.05, 1.0, 0.70, "保留的低振幅交易日占比")
_RSRS_N = ParameterSpec("integer", 5, 40, 18, "高低价 OLS 回归窗口（交易日）")
_RSRS_M = ParameterSpec("integer", 20, 400, 250, "修正斜率标准化窗口（交易日）")
_MONTHLY_MA_MONTHS = ParameterSpec("integer", 2, 12, 10, "月线均线周期（月）")
_MONTHLY_RETURN_MONTHS = ParameterSpec("integer", 1, 12, 2, "月线动量回望月数")
_PMI_MONTHS = ParameterSpec("integer", 1, 12, 3, "PMI 动量回看月数")
_AMOUNT_VOLATILITY_PERIOD = ParameterSpec("integer", 5, 250, 20, "成交额波动窗口（交易日）")
_PRICE_VOLUME_CORR_PERIOD = ParameterSpec("integer", 5, 250, 20, "量价相关窗口（交易日）")
# 价量共振参数取研报默认值，范围与 domain.technical.volume_price 的参数声明一致
_PV_RESONANCE_SCHEMA = {
    "bma_window": ParameterSpec("integer", 5, 200, 50, "价格 HMA 窗口（交易日）"),
    "ama_window": ParameterSpec("integer", 10, 250, 100, "量能 HMA 长窗口（交易日）"),
    "lag": ParameterSpec("integer", 1, 20, 3, "价格动量滞后（交易日）"),
    "fast_window": ParameterSpec("integer", 2, 60, 5, "市场划分短均线（交易日）"),
    "slow_window": ParameterSpec("integer", 20, 250, 90, "市场划分长均线（交易日）"),
    "bull_threshold": ParameterSpec("number", 0.5, 2.0, 1.125, "多头市场开仓阈值"),
    "bear_threshold": ParameterSpec("number", 0.5, 2.0, 1.275, "空头市场开仓阈值"),
}
# 滚动估值分位：窗口按估值有效观测（交易日）计，默认约 5 年；
# 上限 3000 覆盖 index_valuation 全部历史（2014-10 起），此时与入库扩张分位一致
_VALUATION_PERCENTILE_SCHEMA = {
    "field": ParameterSpec(
        "choice",
        None,
        None,
        "pe",
        "估值字段：pe=PE(TTM)，pb=PB，mean=PE 与 PB 滚动分位的算术平均",
        choices=("pe", "pb", "mean"),
    ),
    "window": ParameterSpec("integer", 60, 3000, 1250, "滚动窗口（交易日，约 250 日/年）"),
    "min_periods": ParameterSpec(
        "integer", 1, 3000, 250, "最少样本数（交易日），不足时不出值；超过窗口时按窗口截断"
    ),
}

# 绝对点位类因子（均线、ATR、通道、月线均线、收盘价）只适合与同一指数的价格
# 比较，跨指数横截面比较没有意义，适用位置收敛为择时与过滤。
_LEVEL_USAGE = (USAGE_TIMING, USAGE_FILTER)
# 截面量价因子：经截面 IC 检验晋升，用于评分 / 过滤 / 排序，不作为择时综合分输入。
_CROSS_SECTION_USAGE = (USAGE_SCORE, USAGE_FILTER, USAGE_RANK)
# 时序开仓信号：经各指数时序检验晋升，用于择时与指数自身过滤，不参与截面评分。
_SIGNAL_USAGE = (USAGE_TIMING, USAGE_FILTER)


# 依赖最高/最低价的模板：当日高低价缺失时这些因子无法计算，回测候选池需提前剔除。
OHLC_DEPENDENT_TEMPLATE_IDS: frozenset[str] = frozenset(
    {
        "atr",
        "donchian_high",
        "donchian_low",
        "low_amplitude_momentum",
        "kdj",
        "monthly_ma",
        "monthly_return",
        "monthly_up_streak",
        "pattern_event",
        "price_gap",
        "price_level",
        "price_position_ir",
        "rsrs",
        "td_sequential",
        "trendline",
    }
)


# 回望随参数可远超全局预加载窗口、且只依赖估值数据的模板。回测的全局预加载窗口
# （行情与估值共用，默认参数下全部模板 lookback 的最大值）不计入这些模板，避免一个
# 5 年估值窗口把所有回测的行情预加载与计算日历拉长；回测改为按策略实际实例的
# 回望单独扩展估值预加载（见 BacktestService._ensure_valuation_history）。
STRATEGY_SCOPED_VALUATION_TEMPLATE_IDS: frozenset[str] = frozenset({"valuation_percentile"})


class FactorResolutionError(ValueError):
    """因子引用无法解析为模板实例。"""


@runtime_checkable
class FactorAliasLike(Protocol):
    """策略配置中单别名声明的结构契约（template_id + params）。"""

    @property
    def template_id(self) -> str:
        """目标模板 ID。"""
        ...

    @property
    def params(self) -> Mapping[str, Any]:
        """参数覆盖。"""
        ...


@dataclass(frozen=True, eq=False)
class FactorInstance:
    """一次具体因子计算的执行身份。

    Attributes:
        instance_id: 实例标识，等于策略中的引用名（别名或模板 ID）。
        label: 展示名，如「20日均线」。
        template: 所属模板。
        params: 已规范化的完整参数字典。
        computer: 按参数创建的计算器。
    """

    instance_id: str
    label: str
    template: FactorTemplate
    params: Mapping[str, Any]
    computer: FactorComputer

    @property
    def template_id(self) -> str:
        """所属模板 ID。"""
        return self.template.template_id

    @property
    def dedup_key(self) -> tuple[str, str]:
        """同参去重键：模板 ID + 规范化参数文本。"""
        return (self.template.template_id, self.template.normalize_text(self.params))

    @property
    def lookback_days(self) -> int:
        """该实例所需的回望自然日数。

        派生因子模板自身回望为 0：实例回望取依赖的最大回望，再加上时序函数窗口
        折算的自然日（依赖要在向前扩展的交易日上也有值）。
        """
        from quant_etf_api.factors.builtins.derived import ExpressionComputer  # noqa: PLC0415

        computer = self.computer
        if isinstance(computer, ExpressionComputer):
            deps = max((dep.lookback_days for dep in computer.dependencies.values()), default=0)
            window = computer.series_window
            return deps + (period_lookback_days(window) if window else 0)
        return self.template.lookback_days(self.params)

    def to_payload(self) -> dict[str, Any]:
        """转换为接口/报告展示字典。

        Returns:
            含 template_id / template_version / params 的字典。
        """
        return {
            "template_id": self.template.template_id,
            "template_version": self.template.version,
            "params": dict(self.params),
        }


class FactorTemplateRegistry:
    """因子模板注册表，以 template_id 为 key。"""

    def __init__(self) -> None:
        """初始化空注册表。"""
        self._templates: dict[str, FactorTemplate] = {}

    def register(self, template: FactorTemplate) -> None:
        """登记一个模板。

        Args:
            template: 待登记的因子模板。

        Raises:
            ValueError: template_id 重复。
        """
        if template.template_id in self._templates:
            raise ValueError(f"因子模板 {template.template_id} 已注册，请勿重复注册")
        self._templates[template.template_id] = template

    def all(self) -> list[FactorTemplate]:
        """返回全部已登记模板（按 template_id 升序）。"""
        return [self._templates[key] for key in sorted(self._templates)]

    def get(self, template_id: str) -> FactorTemplate | None:
        """按 template_id 查找模板，未找到返回 None。

        Args:
            template_id: 模板标识。
        """
        return self._templates.get(template_id)

    def ids(self) -> list[str]:
        """返回全部模板 ID（升序）。"""
        return sorted(self._templates)

    def registration_order(self, template_id: str) -> int | None:
        """返回模板的登记序号（从 0 开始），未登记返回 None。

        ``factor_definition`` 不记录创建时间；内置模板在 ``build_default_templates``
        中分块（可调参 → 结构 / 成分股 / 序列 → 零参数 → 派生）登记，块内按新增
        先后追加，因子中心以登记序号作为模板的创建顺序展示。

        Args:
            template_id: 模板标识。
        """
        for index, key in enumerate(self._templates):
            if key == template_id:
                return index
        return None

    def resolve(
        self,
        ref: str,
        factor_aliases: Mapping[str, FactorAliasLike] | None = None,
        *,
        _stack: tuple[str, ...] = (),
    ) -> FactorInstance:
        """把策略中的因子引用解析成可执行实例。

        Args:
            ref: 因子引用名（策略别名或模板 ID）。
            factor_aliases: 策略声明的别名声明的映射，None 表示无别名声明。

        Returns:
            FactorInstance。

        Raises:
            FactorResolutionError: 引用了未声明的别名、未知模板，或参数不合法。
        """
        alias = (factor_aliases or {}).get(ref)
        if alias is not None:
            template = self._templates.get(alias.template_id)
            if template is None:
                raise FactorResolutionError(
                    f"别名 {ref} 指向未注册的模板 {alias.template_id}，可用模板：{self.ids()}"
                )
            params: Mapping[str, Any] = dict(alias.params or {})
        else:
            template = self._templates.get(ref)
            if template is None:
                raise FactorResolutionError(
                    f"未知因子 {ref}：既未在 factor_aliases 中声明，也不是已注册模板"
                    f"（可用模板：{self.ids()}）"
                )
            params = {}

        try:
            resolved = template.resolve_params(params)
            computer = template.build_computer(resolved)
        except ValueError as exc:
            raise FactorResolutionError(f"因子 {ref} 参数不合法：{exc}") from exc

        instance = FactorInstance(
            instance_id=ref,
            label=template.label(resolved),
            template=template,
            params=resolved,
            computer=computer,
        )
        self._bind_derived(instance, factor_aliases, (*_stack, ref))
        return instance

    def _bind_derived(
        self,
        instance: FactorInstance,
        factor_aliases: Mapping[str, FactorAliasLike] | None,
        stack: tuple[str, ...],
    ) -> None:
        """派生因子（expr 模板）：递归解析表达式引用的依赖并绑定到计算器。

        Args:
            instance: 刚解析出的实例。
            factor_aliases: 策略别名声明。
            stack: 当前解析链（用于发现循环引用）。

        Raises:
            FactorResolutionError: 依赖无法解析或存在循环引用。
        """
        from quant_etf_api.factors.builtins.derived import ExpressionComputer  # noqa: PLC0415

        computer = instance.computer
        if not isinstance(computer, ExpressionComputer):
            return
        dependencies: dict[str, FactorInstance] = {}
        for dep in computer.refs:
            if dep in stack:
                raise FactorResolutionError(
                    f"派生因子 {instance.instance_id} 存在循环引用：{' → '.join((*stack, dep))}"
                )
            if len(stack) > _MAX_DERIVED_DEPTH:
                raise FactorResolutionError(f"派生因子嵌套超过 {_MAX_DERIVED_DEPTH} 层")
            dependencies[dep] = self.resolve(dep, factor_aliases, _stack=stack)
        computer.bind_dependencies(dependencies)

    def resolve_params(
        self,
        template_id: str,
        params: Mapping[str, Any] | None = None,
    ) -> FactorInstance:
        """按显式模板 ID 与参数解析实例，供因子查询接口直接使用。

        Args:
            template_id: 因子模板 ID。
            params: 参数覆盖，None 表示默认口径。

        Returns:
            FactorInstance，实例 ID 等于模板 ID。

        Raises:
            FactorResolutionError: 模板未注册。
            FactorParameterError: 参数不合法。
        """
        template = self._templates.get(template_id)
        if template is None:
            raise FactorResolutionError(f"未知因子模板 {template_id}：可用模板 {self.ids()}")
        resolved = template.resolve_params(params)
        instance = FactorInstance(
            instance_id=template_id,
            label=template.label(resolved),
            template=template,
            params=resolved,
            computer=template.build_computer(resolved),
        )
        # 直接按模板查询派生因子时，依赖只能是模板 ID（默认参数）
        self._bind_derived(instance, None, (template_id,))
        return instance

    def resolve_all(
        self,
        refs: Iterable[str],
        factor_aliases: Mapping[str, FactorAliasLike] | None = None,
    ) -> dict[str, FactorInstance]:
        """批量解析因子引用。

        Args:
            refs: 因子引用名集合（可重复）。
            factor_aliases: 策略别名声明映射。

        Returns:
            {引用名: FactorInstance}；解析失败的引用直接抛错。

        Raises:
            FactorResolutionError: 任一引用无法解析。
        """
        resolved: dict[str, FactorInstance] = {}
        for ref in refs:
            if ref not in resolved:
                resolved[ref] = self.resolve(ref, factor_aliases)
        return resolved

    @staticmethod
    def max_lookback_days(instances: Iterable[FactorInstance]) -> int:
        """返回本次计算所需的最大回望自然日数。

        Args:
            instances: 本次实际计算的因子实例。

        Returns:
            最大回望自然日数；无实例时返回 90 作为兜底。
        """
        return max((instance.lookback_days for instance in instances), default=90)


def _period_lookback(params: Mapping[str, Any]) -> int:
    """按周期参数推导回望自然日数（技术指标通用口径）。

    Args:
        params: 已规范化参数，需含 period。

    Returns:
        回望自然日数。
    """
    return period_lookback_days(int(params["period"]))


def _max_period_lookback(params: Mapping[str, Any]) -> int:
    """按多个周期参数中的最大值推导回望自然日数。

    Args:
        params: 已规范化参数，所有值均为交易日周期。

    Returns:
        回望自然日数，按最大窗口推导。
    """
    return period_lookback_days(max(int(value) for value in params.values()))


def _period_label(suffix: str) -> Callable[[Mapping[str, Any]], str]:
    """构造「N + 后缀」形式的实例展示名生成函数。

    Args:
        suffix: 中文后缀，如「日均线」。

    Returns:
        接收规范化参数、返回展示名的函数。
    """

    def _label(params: Mapping[str, Any]) -> str:
        return f"{params['period']}{suffix}"

    return _label


def _low_amplitude_label(params: Mapping[str, Any]) -> str:
    """构造低振幅动量的实例展示名。

    Args:
        params: 已规范化参数（period + low_amplitude_ratio）。

    Returns:
        形如「160日低振幅动量（70%）」的展示名。
    """
    return f"{params['period']}日低振幅动量（{int(float(params['low_amplitude_ratio']) * 100)}%）"


def _sharpe_label(params: Mapping[str, Any]) -> str:
    """构造风险调整动量的实例展示名。

    Args:
        params: 已规范化参数（period + volatility_period）。

    Returns:
        形如「60日风险调整动量（波动率20日）」的展示名。
    """
    return f"{params['period']}日风险调整动量（波动率{params['volatility_period']}日）"


def _rsrs_label(params: Mapping[str, Any]) -> str:
    """构造 RSRS 的实例展示名。

    Args:
        params: 已规范化参数（n + m）。

    Returns:
        形如「RSRS阻力支撑相对强度（18/250）」的展示名。
    """
    return f"RSRS阻力支撑相对强度（{params['n']}/{params['m']}）"


def _valuation_percentile_label(params: Mapping[str, Any]) -> str:
    """生成滚动估值分位的实例展示名，如「PE滚动分位（1250日）」。

    Args:
        params: 已规范化参数（field / window / min_periods）。

    Returns:
        实例展示名。
    """
    field_label = {"pe": "PE", "pb": "PB", "mean": "PE/PB均值"}.get(
        str(params["field"]), str(params["field"])
    )
    return f"{field_label}滚动分位（{params['window']}日）"


def _months_label(suffix: str) -> Callable[[Mapping[str, Any]], str]:
    """构造「N + 月后缀」形式的实例展示名生成函数。

    Args:
        suffix: 中文后缀，如「月均线」。

    Returns:
        接收规范化参数、返回展示名的函数。
    """

    def _label(params: Mapping[str, Any]) -> str:
        return f"{params['months']}{suffix}"

    return _label


# 派生因子最多嵌套层数（派生因子引用派生因子）
_MAX_DERIVED_DEPTH = 4


def _expression_label(params: Mapping[str, Any]) -> str:
    """派生因子实例展示名。"""
    return f"派生：{params.get('expr', '')}"


_COVERAGE_SPEC = ParameterSpec(
    "number", 0.5, 1.0, 0.8, "有效样本权重占比下限（成分股数据不全时缺失）"
)


def _constituent_templates() -> list[FactorTemplate]:
    """成分股聚合因子模板（个股每日指标 / 资金流向 → 指数级）。

    Returns:
        模板列表。
    """
    from quant_etf_api.factors.builtins.constituent import (  # noqa: PLC0415
        ConstituentMainflowComputer,
        ConstituentTurnoverComputer,
        ConstituentValuationComputer,
    )

    return [
        build_template(
            "constituent_turnover",
            lambda p: ConstituentTurnoverComputer(
                str(p["field"]), int(p["window"]), float(p["min_coverage"])
            ),
            parameter_schema={
                "field": ParameterSpec(
                    "choice",
                    None,
                    None,
                    "turnover_rate_f",
                    "换手率口径：turnover_rate_f 自由流通 / turnover_rate 总股本",
                    choices=("turnover_rate_f", "turnover_rate"),
                ),
                "window": ParameterSpec("integer", 1, 120, 20, "滚动均值窗口（交易日）"),
                "min_coverage": _COVERAGE_SPEC,
            },
            compute_lookback_days=lambda p: period_lookback_days(int(p["window"])),
            instance_label=lambda p: f"成分股{p['window']}日换手率（{p['field']}）",
            name="成分股加权换手率",
            description=(
                "成分股换手率（%）按指数权重加权（成分不全带权重时等权）后的 N 日均值；"
                "反映指数整体交易拥挤度。数据来自 Tushare 个股每日指标，覆盖率不足时缺失。"
            ),
            category="constituent",
            required_data=("index_membership", "stock_daily_basic"),
        ),
        build_template(
            "constituent_mainflow",
            lambda p: ConstituentMainflowComputer(int(p["window"]), float(p["min_coverage"])),
            parameter_schema={
                "window": ParameterSpec("integer", 1, 60, 5, "累计窗口（交易日）"),
                "min_coverage": _COVERAGE_SPEC,
            },
            compute_lookback_days=lambda p: period_lookback_days(int(p["window"])),
            instance_label=lambda p: f"成分股{p['window']}日主力净流入占比",
            name="成分股主力净流入占比",
            description=(
                "N 日内成分股（大单 + 特大单）净买入额之和 / 全部买入额之和 × 100（%），"
                "分子分母同为资金流向表金额；正值表示主力资金净流入。"
            ),
            category="constituent",
            required_data=("index_membership", "stock_moneyflow"),
        ),
        build_template(
            "constituent_valuation",
            lambda p: ConstituentValuationComputer(
                str(p["field"]), str(p["stat"]), float(p["min_coverage"])
            ),
            parameter_schema={
                "field": ParameterSpec(
                    "choice",
                    None,
                    None,
                    "pe_ttm",
                    "估值字段：pe_ttm / pb / dv_ttm（股息率）",
                    choices=("pe_ttm", "pb", "dv_ttm"),
                ),
                "stat": ParameterSpec(
                    "choice",
                    None,
                    None,
                    "median",
                    "汇总方式：median 中位数 / harmonic 权重调和平均（与指数整体估值同口径）",
                    choices=("median", "harmonic"),
                ),
                "min_coverage": _COVERAGE_SPEC,
            },
            compute_lookback_days=lambda _p: period_lookback_days(1),
            instance_label=lambda p: f"成分股{p['field']}（{p['stat']}）",
            name="成分股估值汇总",
            description=(
                "当日成分股 PE(TTM) / PB / 股息率的中位数或按指数权重的调和平均；"
                "PE、PB 剔除非正值（亏损 / 净资产为负）。可配合 expr 的 ts_rank 得到估值分位。"
            ),
            category="constituent",
            required_data=("index_membership", "stock_daily_basic"),
        ),
    ]


def _series_templates() -> list[FactorTemplate]:
    """宏观 / 日频市场指标序列模板（市场级，择时与过滤使用）。

    Returns:
        模板列表。
    """
    from quant_etf_api.domain.market_data.indicators import (  # noqa: PLC0415
        MACRO_INDICATOR_CODES,
        MARKET_INDICATORS,
    )
    from quant_etf_api.factors.builtins.series import (  # noqa: PLC0415
        SERIES_MODES,
        MacroSeriesComputer,
        MarketSeriesComputer,
        macro_series_lookback_days,
        market_series_lookback_days,
    )

    mode_desc = "level 当前值（日频为窗口均值）/ change 差值 / pct_change 变化率%"
    return [
        build_template(
            "macro_series",
            lambda p: MacroSeriesComputer(str(p["code"]), str(p["mode"]), int(p["months"])),
            parameter_schema={
                "code": ParameterSpec(
                    "choice",
                    None,
                    None,
                    "m1_yoy",
                    "宏观指标：国内通胀与增长、货币与信用、LPR，及美国 CPI / 非农 / 失业率",
                    choices=MACRO_INDICATOR_CODES,
                ),
                "mode": ParameterSpec(
                    "choice", None, None, "level", mode_desc, choices=SERIES_MODES
                ),
                "months": ParameterSpec("integer", 1, 24, 3, "change / pct_change 的回看月数"),
            },
            compute_lookback_days=lambda p: macro_series_lookback_days(int(p["months"])),
            instance_label=lambda p: f"宏观 {p['code']}（{p['mode']}，{p['months']}月）",
            name="宏观指标序列",
            description=(
                "截止当日已公布的最新一期宏观指标，或相对约 N 个月前一期的差值 / 变化率；"
                "月度指标按发布滞后可见（PMI 次月 1 日；CPI/PPI 次月 15 日；货币、信用、工业增加值、"
                "社零、出口、季度 GDP 次月 20 日；美国非农与失业率次月 12 日、美国 CPI 次月 17 日）。"
                "社融存量同比用 code=sf_stock、mode=pct_change、months=12。"
            ),
            category="macro",
            value_shape=VALUE_SHAPE_MARKET,
            usage=("timing", "filter"),
            required_data=("macro_indicators",),
        ),
        build_template(
            "market_series",
            lambda p: MarketSeriesComputer(str(p["code"]), str(p["mode"]), int(p["window"])),
            parameter_schema={
                "code": ParameterSpec(
                    "choice",
                    None,
                    None,
                    "margin_rzye",
                    "日频市场指标：国债与资金面利率、两融、股指期货基差、期权 PCR、宽基 ETF 净申购、"
                    "美债、汇率、美股等",
                    choices=tuple(MARKET_INDICATORS),
                ),
                "mode": ParameterSpec(
                    "choice", None, None, "level", mode_desc, choices=SERIES_MODES
                ),
                "window": ParameterSpec("integer", 1, 250, 20, "窗口 / 回看交易日数"),
            },
            compute_lookback_days=lambda p: market_series_lookback_days(int(p["window"])),
            instance_label=lambda p: f"市场 {p['code']}（{p['mode']}，{p['window']}日）",
            name="日频市场指标序列",
            description=(
                "日频市场指标（中国国债与 SHIBOR / DR 资金利率、沪深两融、股指期货主力基差与年化基差、"
                "股指期权认沽认购比、宽基 ETF 净申购与份额市值，以及美债收益率、联邦基金利率上限、离岸人民币、"
                "美元指数、美股指数与 VIX）"
                "的 N 日均值，或相对 N 个交易日前的差值 / 变化率；海外指标按 A 股可见交易日入库"
                "（交易日 D 取 D 之前最新的海外收盘）。最新观测超过 15 天未更新视为缺失。"
                "期权 2019-12 起、IM/MO 2022 年起、DR 2017-05 起、金龙指数 2019-05 起才有数据。"
            ),
            category="market",
            value_shape=VALUE_SHAPE_MARKET,
            usage=("timing", "filter"),
            required_data=("macro_indicators",),
        ),
    ]


def _technical_structure_templates() -> list[FactorTemplate]:
    """构建技术结构模板：趋势线、水平支撑阻挡、形态事件、趋势环境、整数关口、TD 序列与跳空缺口。

    几何判定在 ``domain/technical``，与指数 K 线叠加接口共用；各模板以 ``output``
    选择数值分量。窗口上限 400 个交易日，保证任意合法参数的回望不超过回测预加载。

    Returns:
        技术结构模板列表。
    """
    from quant_etf_api.domain.technical.regime import regime_required_bars
    from quant_etf_api.domain.technical.td_sequential import td_required_bars
    from quant_etf_api.factors.builtins.gaps import PriceGapComputer
    from quant_etf_api.factors.builtins.technical_structure import (
        PatternEventComputer,
        PriceLevelComputer,
        RoundNumberDistanceComputer,
        TDSequentialComputer,
        TrendlineComputer,
        TrendRegimeComputer,
    )

    def _choice(default: str, desc: str, choices: tuple[str, ...]) -> ParameterSpec:
        return ParameterSpec("choice", None, None, default, desc, choices=choices)

    span = ParameterSpec("integer", 2, 20, 5, "摆动点左右跨度（交易日）")
    break_pct = ParameterSpec("number", 0.5, 10.0, 2.0, "收盘破位 / 穿越幅度（%）")

    def _window(default: int, minimum: int) -> ParameterSpec:
        return ParameterSpec("integer", minimum, 400, default, "固定尾部窗口（交易日）")

    trendline_schema = {
        "direction": _choice("up", "方向：up 连接摆动低点，down 连接摆动高点", ("up", "down")),
        "window": _window(120, 40),
        "swing_span": span,
        "tolerance_pct": ParameterSpec("number", 0.2, 5.0, 1.0, "触线与越线容差（%）"),
        "break_pct": break_pct,
        "min_touches": ParameterSpec("integer", 2, 6, 3, "有效所需触点数（含两个锚点）"),
        "output": _choice(
            "distance_pct",
            "输出：日均斜率% / 收盘距线% / 触点数 / 距最近触点日数 / 是否有效 / 是否破位",
            TrendlineComputer.outputs,
        ),
    }
    level_schema = {
        "window": _window(250, 60),
        "swing_span": span,
        "tolerance_pct": ParameterSpec("number", 0.2, 5.0, 1.5, "聚类与触达容差（%）"),
        "break_pct": break_pct,
        "output": _choice(
            "support_distance_pct",
            "输出：距最近支撑% / 距最近阻挡% / 支撑触达次数 / 阻挡触达次数 / "
            "最近穿越区域的穿越幅度% / 角色状态（+1 阻挡转支撑，-1 支撑转阻挡，0 无）",
            PriceLevelComputer.outputs,
        ),
    }
    pattern_schema = {
        "window": _window(250, 60),
        "swing_span": span,
        "tolerance_pct": ParameterSpec("number", 0.2, 5.0, 1.5, "回踩、等高与触达容差（%）"),
        "break_pct": break_pct,
        "event_window": ParameterSpec("integer", 1, 60, 10, "确认后状态保持的交易日数"),
        "output": _choice(
            "breakout_retest_hold",
            "输出：趋势线回踩站稳 / 突破回踩站稳 / 跌破收回 / 双顶确认 / 双底确认（0/1）",
            PatternEventComputer.outputs,
        ),
    }
    regime_schema = {
        "period": ParameterSpec("integer", 10, 250, 60, "回望窗口（交易日）"),
        "smooth_period": ParameterSpec("integer", 1, 20, 1, "收盘价 EMA 平滑周期，1 为不平滑"),
        "output": _choice(
            "trend_strength",
            "输出：趋势强度（带符号效率比 -1~1）/ 横盘强度（1 - R²）",
            TrendRegimeComputer.outputs,
        ),
    }
    td_schema = {
        # 回放另需 5 根前置 K 线，上限取 395 使回望不超过 400 根
        "window": ParameterSpec("integer", 40, 395, 120, "状态回放窗口（交易日）"),
        "output": _choice(
            "setup_count",
            "输出：结构计数（-9~+9，负为买入结构）/ 计数（-13~+13）/ 买入结构完成 / "
            "卖出结构完成 / 完美化（±1）/ 买入计数 13 / 卖出计数 13 / "
            "距 TDST 支撑% / 距 TDST 阻力%",
            TDSequentialComputer.outputs,
        ),
    }
    gap_schema = {
        "window": _window(120, 20),
        "min_gap_pct": ParameterSpec(
            "number", 0.0, 5.0, 0.0, "缺口幅度下限（%），0 为任意严格缺口"
        ),
        "breakout_window": ParameterSpec(
            "integer", 5, 250, 20, "突破缺口判定的前高 / 前低回望（交易日），须短于窗口"
        ),
        "fill_window": ParameterSpec("integer", 1, 60, 5, "快速回补：缺口形成后几日内回补"),
        "event_window": ParameterSpec(
            "integer", 1, 60, 5, "突破缺口 / 快速回补 / 岛形反转确认后保持的交易日数"
        ),
        "island_max_bars": ParameterSpec("integer", 1, 30, 10, "岛形反转孤岛最多 K 线根数"),
        "output": _choice(
            "gap_pct",
            "输出：当日缺口幅度% / 隔夜跳空% / 突破缺口（±1）/ 未回补同向缺口串（带符号个数）/ "
            "距最近向上缺口支撑% / 距最近向下缺口阻力% / 快速回补（±1，缺口方向）/ "
            "岛形反转（顶部 −1，底部 +1）",
            PriceGapComputer.outputs,
        ),
    }
    return [
        build_template(
            "trendline",
            lambda p: TrendlineComputer(**p),
            parameter_schema=trendline_schema,
            compute_lookback_days=lambda p: period_lookback_days(int(p["window"])),
            instance_label=lambda p: (
                f"趋势线（{'上升' if p['direction'] == 'up' else '下降'}，"
                f"{p['window']}/{p['swing_span']}）{p['output']}"
            ),
            name="趋势线几何状态",
            description=(
                "固定窗口内由已确认摆动点连成的上升 / 下降趋势线（对数价格），输出日均斜率、"
                "收盘距线、触点数、距最近触点日数、是否有效（触点数达标）与是否破位。"
            ),
            category="technical",
            usage=_LEVEL_USAGE,
        ),
        build_template(
            "price_level",
            lambda p: PriceLevelComputer(**p),
            parameter_schema=level_schema,
            compute_lookback_days=lambda p: period_lookback_days(int(p["window"])),
            instance_label=lambda p: (
                f"水平支撑阻挡（{p['window']}/{p['swing_span']}）{p['output']}"
            ),
            name="水平支撑与阻挡",
            description=(
                "固定窗口内摆动高低点按价格聚类形成水平区域，输出最近支撑 / 阻挡距离与触达次数、"
                "最近穿越区域的穿越幅度与角色互换状态。"
            ),
            category="technical",
            usage=_LEVEL_USAGE,
        ),
        build_template(
            "pattern_event",
            lambda p: PatternEventComputer(**p),
            parameter_schema=pattern_schema,
            compute_lookback_days=lambda p: period_lookback_days(int(p["window"])),
            instance_label=lambda p: (
                f"形态事件（{p['window']}/{p['swing_span']}/{p['event_window']}）{p['output']}"
            ),
            name="形态与事件链",
            description=(
                "有顺序的事件链 0/1 状态：趋势线回踩站稳、突破回踩站稳、跌破收回、"
                "双顶 / 双底颈线确认；确认后保持 event_window 个交易日，失效即归 0。"
            ),
            category="technical",
            usage=_LEVEL_USAGE,
        ),
        build_template(
            "trend_regime",
            lambda p: TrendRegimeComputer(**p),
            parameter_schema=regime_schema,
            compute_lookback_days=lambda p: period_lookback_days(
                regime_required_bars(int(p["period"]), int(p["smooth_period"]))
            ),
            instance_label=lambda p: f"趋势环境（{p['period']}/{p['smooth_period']}）{p['output']}",
            name="趋势与横盘环境",
            description=(
                "趋势强度为带符号效率比（净变动 / 路径长度，-1~1），横盘强度为对数价格对时间"
                " OLS 的 1 - R²；可先对收盘价做 EMA 平滑。"
            ),
            category="technical",
            usage=_LEVEL_USAGE,
        ),
        build_template(
            "round_number_distance",
            lambda p: RoundNumberDistanceComputer(step=float(p["step"])),
            parameter_schema={
                "step": ParameterSpec("number", 1.0, 10000.0, 100.0, "整数关口步长（点）"),
            },
            compute_lookback_days=lambda p: period_lookback_days(1),
            instance_label=lambda p: f"整数关口距离（步长 {p['step']:g}）",
            name="整数关口距离",
            description="收盘价相对最近整数关口（步长 step 的整数倍）的有符号百分比距离。",
            category="technical",
            usage=_LEVEL_USAGE,
        ),
        build_template(
            "td_sequential",
            lambda p: TDSequentialComputer(**p),
            parameter_schema=td_schema,
            compute_lookback_days=lambda p: period_lookback_days(
                td_required_bars(int(p["window"]))
            ),
            instance_label=lambda p: f"TD 序列（{p['window']}）{p['output']}",
            name="TD 序列（DeMark）",
            description=(
                "DeMark TD 序列原版口径：结构计数（连续 9 根收盘对比 4 根前收盘，含翻转与完美化）、"
                "TDST 支撑阻力、计数 13（收盘对比 2 根前高低价，含第 8 根限定与取消规则）；"
                "状态在固定窗口内回放。"
            ),
            category="technical",
            usage=_LEVEL_USAGE,
        ),
        build_template(
            "price_gap",
            lambda p: PriceGapComputer(**p),
            parameter_schema=gap_schema,
            compute_lookback_days=lambda p: period_lookback_days(int(p["window"])),
            instance_label=lambda p: (
                f"跳空缺口（{p['window']}/{p['min_gap_pct']:g}%）{p['output']}"
            ),
            name="跳空缺口",
            description=(
                "严格跳空缺口（当日最低价高于前日最高价，或镜像）：当日缺口幅度、隔夜跳空、"
                "突破缺口、未回补同向缺口串、缺口支撑 / 阻力距离、快速回补与岛形反转状态；"
                "只统计固定窗口内形成的缺口。"
            ),
            category="technical",
            usage=_LEVEL_USAGE,
        ),
    ]


def build_default_templates() -> list[FactorTemplate]:
    """构建全部内置因子模板。

    模板目录按「同一计算逻辑只登记一个模板」组织：周期、窗口、比例等可调
    数值一律声明为 ``parameter_schema``，不再为每个固定取值单独注册模板；
    计算逻辑确实不含可调数值的模板为零参数模板，元数据与固定口径取自计算器
    自述的 FactorSpec，同一份元数据不在两处维护。

    Returns:
        因子模板列表。
    """
    from quant_etf_api.factors.builtins.breadth import BreadthMAComputer
    from quant_etf_api.factors.builtins.erp import ERPComputer, ERPPercentileComputer
    from quant_etf_api.factors.builtins.index_panel_factors import (
        IndexDiffusionRatioComputer,
        RRGIndustryMatchComputer,
    )
    from quant_etf_api.factors.builtins.macro import PMIMomentumComputer, pmi_lookback_days
    from quant_etf_api.factors.builtins.momentum import (
        DaysDownUpComputer,
        LowAmplitudeMomentumComputer,
        PricePositionIrComputer,
        ReturnComputer,
        RsrsComputer,
        SharpeComputer,
        low_amplitude_lookback_days,
        rsrs_lookback_days,
    )
    from quant_etf_api.factors.builtins.monthly import (
        MonthlyMAComputer,
        MonthlyReturnComputer,
        MonthlyStreakComputer,
        monthly_lookback_days,
    )
    from quant_etf_api.factors.builtins.oscillators import KDJComputer, MACDComputer
    from quant_etf_api.factors.builtins.price import ChangePctComputer, ClosePriceComputer
    from quant_etf_api.factors.builtins.technical import (
        ATRComputer,
        DaysBeyondUpperLowerComputer,
        DonchianHighComputer,
        DonchianLowComputer,
        DrawdownComputer,
        MAComputer,
        MADeviationComputer,
        RSIComputer,
    )
    from quant_etf_api.factors.builtins.valuation import (
        PBPercentileComputer,
        PEPercentileComputer,
        ValuationPercentileComputer,
    )
    from quant_etf_api.factors.builtins.volatility import (
        HighLowRangeComputer,
        ReturnStdComputer,
        VolatilityComputer,
    )
    from quant_etf_api.factors.builtins.volume import AmountRatioComputer, VolumeRatioComputer
    from quant_etf_api.factors.builtins.volume_price import (
        AmountVolatilityComputer,
        PriceVolumeCorrComputer,
        PvResonanceComputer,
        pv_resonance_lookback_days,
    )

    templates: list[FactorTemplate] = []

    # ── 可调参模板 ──────────────────────────────────────────────────────
    tunable: list[FactorTemplate] = [
        build_template(
            "sma",
            lambda p: MAComputer(period=int(p["period"])),
            parameter_schema={"period": _SMA_PERIOD},
            compute_lookback_days=_period_lookback,
            instance_label=_period_label("日均线"),
            name="简单移动平均线",
            description="收盘价的 N 日简单移动平均，用于趋势判定与均线比较。",
            category="technical",
            usage=_LEVEL_USAGE,
        ),
        build_template(
            "return",
            lambda p: ReturnComputer(period=int(p["period"])),
            parameter_schema={"period": _RETURN_PERIOD},
            compute_lookback_days=_period_lookback,
            instance_label=_period_label("日收益率"),
            name="N 日累计收益率",
            description="指数近 N 个交易日的收盘价涨跌幅（%），衡量动量。",
            category="momentum",
        ),
        build_template(
            "return_std",
            lambda p: ReturnStdComputer(period=int(p["period"])),
            parameter_schema={"period": _RETURN_STD_PERIOD},
            compute_lookback_days=_period_lookback,
            instance_label=_period_label("日收益率标准差"),
            name="N 日收益率标准差",
            description="近 N 个交易日日收益率的标准差（不年化），衡量波动水平。",
            category="volatility",
        ),
        build_template(
            "rsi",
            lambda p: RSIComputer(period=int(p["period"])),
            parameter_schema={"period": _RSI_PERIOD},
            compute_lookback_days=_period_lookback,
            instance_label=_period_label("日RSI"),
            name="相对强弱指标",
            description=(
                "近 N 日平均涨幅与平均跌幅之比映射到 0-100 的相对强弱指标"
                "（简单平均口径，无涨跌时为 50）。"
            ),
            category="technical",
        ),
        build_template(
            "macd",
            lambda p: MACDComputer(
                fast_period=int(p["fast_period"]),
                slow_period=int(p["slow_period"]),
                signal_period=int(p["signal_period"]),
                output=str(p["output"]),
            ),
            parameter_schema={
                "fast_period": _MACD_FAST,
                "slow_period": _MACD_SLOW,
                "signal_period": _MACD_SIGNAL,
                "output": _MACD_OUTPUT,
            },
            compute_lookback_days=lambda p: period_lookback_days(
                max(
                    40,
                    int(p["slow_period"]) + int(p["signal_period"]) * 3,
                )
            ),
            instance_label=lambda p: (
                f"MACD({p['fast_period']},{p['slow_period']},{p['signal_period']})"
                f" {p['output']}"
            ),
            name="MACD 趋势振荡",
            description="收盘价的 MACD DIF、DEA 或两倍柱体，可选择输出分量。",
            category="technical",
            usage=_LEVEL_USAGE,
        ),
        build_template(
            "kdj",
            lambda p: KDJComputer(
                period=int(p["period"]),
                k_smooth=int(p["k_smooth"]),
                d_smooth=int(p["d_smooth"]),
                output=str(p["output"]),
            ),
            parameter_schema={
                "period": _KDJ_PERIOD,
                "k_smooth": _KDJ_K_SMOOTH,
                "d_smooth": _KDJ_D_SMOOTH,
                "output": _KDJ_OUTPUT,
            },
            compute_lookback_days=lambda p: period_lookback_days(
                int(p["period"]) + int(p["k_smooth"]) + int(p["d_smooth"]) + 5
            ),
            instance_label=lambda p: (
                f"KDJ({p['period']},{p['k_smooth']},{p['d_smooth']}) {p['output']}"
            ),
            name="KDJ 随机振荡",
            description="RSV 经 K、D 简单平滑后的 K、D、J 分量，可选择输出。",
            category="technical",
            usage=_LEVEL_USAGE,
        ),
        build_template(
            "atr",
            lambda p: ATRComputer(period=int(p["period"])),
            parameter_schema={"period": _ATR_PERIOD},
            compute_lookback_days=_period_lookback,
            instance_label=_period_label("日ATR"),
            name="平均真实波幅",
            description="近 N 日真实波幅均值，衡量价格波动幅度。",
            category="technical",
            usage=_LEVEL_USAGE,
        ),
        build_template(
            "volatility",
            lambda p: VolatilityComputer(period=int(p["period"])),
            parameter_schema={"period": _VOLATILITY_PERIOD},
            compute_lookback_days=_period_lookback,
            instance_label=_period_label("日年化波动率"),
            name="N 日年化波动率",
            description=(
                "近 N 个交易日日收益率的年化标准差（%），"
                "公式 std(N 个日收益率, ddof=1) × sqrt(252) × 100。"
            ),
            category="volatility",
        ),
        build_template(
            "volume_ratio",
            lambda p: VolumeRatioComputer(period=int(p["period"])),
            parameter_schema={"period": _VOLUME_RATIO_PERIOD},
            compute_lookback_days=_period_lookback,
            instance_label=_period_label("日量比"),
            name="N 日量比",
            description=(
                "当日成交量与此前 N 个交易日平均成交量的比值，量比>1 表示相对放量；"
                "历史不足 N 日时为空。"
            ),
            category="volume",
        ),
        build_template(
            "amount_ratio",
            lambda p: AmountRatioComputer(period=int(p["period"])),
            parameter_schema={"period": _AMOUNT_RATIO_PERIOD},
            compute_lookback_days=_period_lookback,
            instance_label=_period_label("日成交额量比"),
            name="N 日成交额量比",
            description=(
                "当日成交额与此前 N 个交易日平均成交额的比值，"
                "量比>1 表示相对放量，反映资金参与度变化；历史不足 N 日时为空。"
            ),
            category="volume",
        ),
        build_template(
            "high_low",
            lambda p: HighLowRangeComputer(period=int(p["period"])),
            parameter_schema={"period": _HIGH_LOW_PERIOD},
            compute_lookback_days=_period_lookback,
            instance_label=_period_label("日区间宽度"),
            name="N 日区间宽度",
            description=(
                "近 N 个交易日最高收盘与最低收盘之间的区间宽度（%），"
                "公式 (最高收盘 − 最低收盘) / 最低收盘 × 100。"
            ),
            category="volatility",
        ),
        build_template(
            "donchian_high",
            lambda p: DonchianHighComputer(period=int(p["period"])),
            parameter_schema={"period": _DONCHIAN_PERIOD},
            compute_lookback_days=_period_lookback,
            instance_label=_period_label("日通道上轨"),
            name="Donchian 通道上轨",
            description="当日之前 N 个交易日（不含当日）的最高价，用于突破策略。",
            category="technical",
            usage=_LEVEL_USAGE,
        ),
        build_template(
            "donchian_low",
            lambda p: DonchianLowComputer(period=int(p["period"])),
            parameter_schema={"period": _DONCHIAN_PERIOD},
            compute_lookback_days=_period_lookback,
            instance_label=_period_label("日通道下轨"),
            name="Donchian 通道下轨",
            description="当日之前 N 个交易日（不含当日）的最低价，用于止损策略。",
            category="technical",
            usage=_LEVEL_USAGE,
        ),
        build_template(
            "drawdown",
            lambda p: DrawdownComputer(period=int(p["period"])),
            parameter_schema={"period": _DRAWDOWN_PERIOD},
            compute_lookback_days=_period_lookback,
            instance_label=_period_label("日回撤幅度"),
            name="N 日回撤幅度",
            description=(
                "当前收盘价相对近 N 个交易日最高收盘价的回撤幅度（%），"
                "返回负数或零；payload 附自峰值以来的水下交易日数。"
            ),
            category="technical",
        ),
        build_template(
            "ma_deviation",
            lambda p: MADeviationComputer(period=int(p["period"])),
            parameter_schema={"period": _MA_DEVIATION_PERIOD},
            compute_lookback_days=_period_lookback,
            instance_label=_period_label("日均线乖离率"),
            name="N 日均线乖离率",
            description=("当前收盘价相对 N 日均线的偏离百分比（%），正值表示价格位于均线上方。"),
            category="technical",
        ),
        build_template(
            "price_position_ir",
            lambda p: PricePositionIrComputer(period=int(p["period"])),
            parameter_schema={"period": _POSITION_IR_PERIOD},
            compute_lookback_days=_period_lookback,
            instance_label=_period_label("日日内位置信息比率"),
            name="N 日日内位置信息比率",
            description=(
                "近 N 个交易日日内位置比率 (close − open) / (high − low) 的"
                "均值与标准差之比（信息比率）。"
            ),
            category="momentum",
        ),
        build_template(
            "days_beyond_upper_lower",
            lambda p: DaysBeyondUpperLowerComputer(period=int(p["period"])),
            parameter_schema={"period": _DAYS_BEYOND_PERIOD},
            compute_lookback_days=_period_lookback,
            instance_label=_period_label("日超越均值±标准差天数差"),
            name="N 日超越均值±标准差天数差",
            description=(
                "近 N 个交易日收盘价高于 mean+std 的天数减去低于 mean−std 的天数"
                "（mean/std 取同一窗口，ddof=1）。"
            ),
            category="technical",
        ),
        build_template(
            "breadth_ma_pct",
            lambda p: BreadthMAComputer(period=int(p["period"])),
            parameter_schema={"period": _BREADTH_PERIOD},
            compute_lookback_days=_period_lookback,
            instance_label=lambda p: f"MA{p['period']}市场宽度",
            name="市场宽度",
            description=(
                "全市场活跃指数中收盘价站上自身 N 日均线的占比（0-100），"
                "衡量上升趋势扩散程度。市场级因子，适合择时或过滤。"
            ),
            category="technical",
        ),
        build_template(
            "sharpe",
            lambda p: SharpeComputer(
                period=int(p["period"]), volatility_period=int(p["volatility_period"])
            ),
            parameter_schema={
                "period": _SHARPE_PERIOD,
                "volatility_period": _SHARPE_VOL_PERIOD,
            },
            compute_lookback_days=_max_period_lookback,
            instance_label=_sharpe_label,
            name="风险调整动量",
            description=(
                "收益窗口涨跌幅(%) / 波动率窗口年化波动率(%)，"
                "衡量每单位波动获得的收益，值越高表示动量越稳健。"
            ),
            category="momentum",
        ),
        build_template(
            "low_amplitude_momentum",
            lambda p: LowAmplitudeMomentumComputer(
                period=int(p["period"]),
                low_amplitude_ratio=float(p["low_amplitude_ratio"]),
            ),
            parameter_schema={
                "period": _LOW_AMPLITUDE_PERIOD,
                "low_amplitude_ratio": _LOW_AMPLITUDE_RATIO,
            },
            compute_lookback_days=lambda p: low_amplitude_lookback_days(int(p["period"])),
            instance_label=_low_amplitude_label,
            name="低振幅条件动量",
            description=(
                "最近 N 个交易日按日振幅(high/low−1)从低到高排序，"
                "累加最低振幅 λ 比例交易日的收盘价日收益率（%）。"
            ),
            category="momentum",
        ),
        build_template(
            "rsrs",
            lambda p: RsrsComputer(n=int(p["n"]), m=int(p["m"])),
            parameter_schema={"n": _RSRS_N, "m": _RSRS_M},
            compute_lookback_days=lambda p: rsrs_lookback_days(int(p["n"]), int(p["m"])),
            instance_label=_rsrs_label,
            name="RSRS阻力支撑相对强度",
            description=(
                "近 N 个交易日最高价对最低价做 OLS 回归，取斜率 β × R² 为修正值，"
                "再对最近 M 个交易日的修正值序列做 z-score 标准化，输出标准分。"
            ),
            category="momentum",
        ),
        build_template(
            "monthly_ma",
            lambda p: MonthlyMAComputer(months=int(p["months"])),
            parameter_schema={"months": _MONTHLY_MA_MONTHS},
            compute_lookback_days=lambda p: monthly_lookback_days(int(p["months"])),
            instance_label=_months_label("月均线"),
            name="月线均线",
            description="指数近 N 个月线收盘价的简单移动平均，从日线实时聚合。",
            category="technical",
            usage=_LEVEL_USAGE,
        ),
        build_template(
            "monthly_return",
            lambda p: MonthlyReturnComputer(months=int(p["months"])),
            parameter_schema={"months": _MONTHLY_RETURN_MONTHS},
            compute_lookback_days=lambda p: monthly_lookback_days(int(p["months"])),
            instance_label=_months_label("月收益率"),
            name="月线动量",
            description="指数近 N 个月的收益率（%），基于月线收盘价。",
            category="momentum",
        ),
        build_template(
            "pmi_momentum",
            lambda p: PMIMomentumComputer(months=int(p["months"])),
            parameter_schema={"months": _PMI_MONTHS},
            compute_lookback_days=lambda p: pmi_lookback_days(int(p["months"])),
            instance_label=_months_label("个月PMI动量"),
            name="PMI 动量",
            description=(
                "截止当日已公布的最新制造业 PMI 与约 N 个月前 PMI 的差值"
                "（参考月 PMI 次月起可见），衡量经济扩张/收缩趋势变化。"
            ),
            category="macro",
        ),
        # ── 量价类因子（QuantsPlaybook 第一批晋升）──
        build_template(
            "amount_volatility",
            lambda p: AmountVolatilityComputer(period=int(p["period"])),
            parameter_schema={"period": _AMOUNT_VOLATILITY_PERIOD},
            compute_lookback_days=_period_lookback,
            instance_label=_period_label("日成交额波动"),
            name="成交额波动（标准化）",
            description=(
                "−Std(成交额, N) / Mean(成交额, N)：成交额越稳定取值越高"
                "（华西《行业有效量价因子与行业轮动》，原版标准差按均值标准化以便跨指数比较）；"
                "成交额缺失或为 0 时为空。"
            ),
            category="volume",
            usage=_CROSS_SECTION_USAGE,
        ),
        build_template(
            "price_volume_corr",
            lambda p: PriceVolumeCorrComputer(period=int(p["period"])),
            parameter_schema={"period": _PRICE_VOLUME_CORR_PERIOD},
            compute_lookback_days=_period_lookback,
            instance_label=_period_label("日量价相关"),
            name="量价相关",
            description=(
                "−Corr(收盘价, 成交量, N)：放量下跌 / 缩量上涨等量价背离时取值高"
                "（华西《行业有效量价因子与行业轮动》）；成交量缺失或为 0 时为空。"
            ),
            category="volume",
            usage=_CROSS_SECTION_USAGE,
        ),
        build_template(
            "pv_resonance",
            lambda p: PvResonanceComputer(p),
            parameter_schema=_PV_RESONANCE_SCHEMA,
            compute_lookback_days=pv_resonance_lookback_days,
            instance_label=lambda p: (
                f"价量共振（{p['bma_window']}/{p['ama_window']}，"
                f"阈值 {p['bull_threshold']}/{p['bear_threshold']}）"
            ),
            name="价量共振",
            description=(
                "价格 HMA 动量 × 量能 HMA 比值，除以按 MA(fast)/MA(slow) 多空划分的开仓阈值"
                "得到共振比，> 1 为开仓条件（华创《成交量的奥秘》）。Filter 用 gt 1；"
                "Timing 配合 resonance_score 变换（> 1 记 100 分，否则 0 分）。"
            ),
            category="volume",
            usage=_SIGNAL_USAGE,
        ),
        build_template(
            "valuation_percentile",
            lambda p: ValuationPercentileComputer(p),
            parameter_schema=_VALUATION_PERCENTILE_SCHEMA,
            compute_lookback_days=lambda p: period_lookback_days(int(p["window"])),
            instance_label=_valuation_percentile_label,
            name="滚动估值分位",
            description=(
                "从 index_valuation 原始 PE/PB 现算最近 N 个交易日（含当日）的滚动历史百分位"
                "（0-100，越低越便宜），口径与入库扩张分位 pe_percentile/pb_percentile 一致、"
                "只是样本截成固定窗口；窗口覆盖全部历史时两者相同。当日无估值或样本不足"
                " min_periods 时缺失。仅有估值数据覆盖的宽基指数可用。"
            ),
            category="valuation",
            required_data=("index_valuation",),
            native_0_100=True,
        ),
    ]
    templates.extend(tunable)
    templates.extend(_technical_structure_templates())
    templates.extend(_constituent_templates())
    templates.extend(_series_templates())
    rate_source = {
        "rate_source": ParameterSpec(
            "choice",
            None,
            None,
            "lpr",
            "无风险利率：lpr（1 年期 LPR，缺省）/ cgb10y（10 年期国债收益率）",
            choices=("lpr", "cgb10y"),
        )
    }
    erp_spec, erp_pct_spec = ERPComputer().spec, ERPPercentileComputer().spec
    templates.append(
        build_template(
            "erp",
            lambda p: ERPComputer(str(p["rate_source"])),
            parameter_schema=rate_source,
            compute_lookback_days=lambda _p: erp_spec.lookback_days,
            name=erp_spec.name,
            version="1.1.0",
            description=(
                "股权风险溢价 ERP = (1/PE × 100) − 无风险利率；rate_source 选 1 年期 LPR（缺省）"
                "或 10 年期国债收益率。ERP 越高表示股票相对债券越有吸引力。"
            ),
            category="valuation",
        )
    )
    templates.append(
        build_template(
            "erp_percentile",
            lambda p: ERPPercentileComputer(str(p["rate_source"])),
            parameter_schema=rate_source,
            compute_lookback_days=lambda _p: erp_pct_spec.lookback_days,
            name=erp_pct_spec.name,
            version="3.1.0",
            description=(
                "当前 ERP 在目标日前 2 年历史 ERP 分布中的百分位（0-100），历史各日用当日已公布的"
                "无风险利率（rate_source：lpr 缺省 / cgb10y）。"
            ),
            category="valuation",
            native_0_100=True,
        )
    )

    # ── 零参数模板 ──────────────────────────────────────────────────────
    zero_param: list[tuple[str, Any]] = [
        ("close_price", lambda _p: ClosePriceComputer()),
        ("change_pct", lambda _p: ChangePctComputer()),
        ("days_down_up", lambda _p: DaysDownUpComputer()),
        ("monthly_up_streak", lambda _p: MonthlyStreakComputer()),
        ("pe_percentile", lambda _p: PEPercentileComputer()),
        ("pb_percentile", lambda _p: PBPercentileComputer()),
        ("index_diffusion_ratio", lambda _p: IndexDiffusionRatioComputer()),
        ("rrg_industry_match_score", lambda _p: RRGIndustryMatchComputer()),
    ]
    for template_id, factory in zero_param:
        templates.append(build_template(template_id, factory))

    # ── 派生因子 ────────────────────────────────────────────────────────
    from quant_etf_api.factors.builtins.derived import (  # noqa: PLC0415
        DEFAULT_EXPRESSION,
        DERIVED_TEMPLATE_ID,
        ExpressionComputer,
    )

    templates.append(
        build_template(
            DERIVED_TEMPLATE_ID,
            lambda p: ExpressionComputer(str(p["expr"])),
            parameter_schema={
                "expr": ParameterSpec(
                    type=PARAM_TYPE_TEXT,
                    minimum=None,
                    maximum=None,
                    default=DEFAULT_EXPRESSION,
                    description=(
                        "表达式：引用其他因子别名 / 模板 ID，支持 + - * / ** 与 "
                        "abs/min/max/log/sqrt/sign，时序函数 delay/delta/ts_mean/ts_std/"
                        "ts_zscore/ts_rank(x, 窗口)，如 dev250 - dev60、ts_zscore(vr, 60)"
                    ),
                )
            },
            instance_label=_expression_label,
        )
    )
    return templates


def build_default_registry() -> FactorTemplateRegistry:
    """构建包含全部内置模板的注册表。

    Returns:
        已登记全部内置模板的 FactorTemplateRegistry。
    """
    registry = FactorTemplateRegistry()
    for template in build_default_templates():
        registry.register(template)
    return registry


_default_registry: FactorTemplateRegistry | None = None


def get_factor_template_registry() -> FactorTemplateRegistry:
    """返回进程级单例模板注册表，首次调用时构建，后续复用。"""
    global _default_registry
    if _default_registry is None:
        _default_registry = build_default_registry()
    return _default_registry
