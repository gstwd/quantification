"""进出场规则测试：引擎阶段、排名占位、增量合成、ATR 止损、事件成交、主循环与配置校验。

覆盖：
1. 进出场阶段：持有资产按离场规则保留 / 离场，未持有资产按入场规则成为候选；
2. 排名：继续持有的资产先占 Top N 名额，剩余名额按名次补入场候选；
3. 增量合成：只交易进出场变化的资产，入场额度不足时等比压缩保留资产；
4. ATR 止损：固定 / 跟踪止损价、ATR 缺失时顺延建档、触发后冷却；
5. 当日目标：进出场事件在非调仓日成交且不被小额换手跳过；
6. 回测主循环端到端：非调仓日入场与离场、ATR 止损清出；
7. 配置结构与服务校验。
"""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any
from unittest import mock

import pytest
from pydantic import ValidationError

from quant_etf_api.domain.portfolio.scaling import compose_signal_positions
from quant_etf_api.domain.strategies.risk_overlay import (
    RiskOverlayState,
    advance_overlay_state,
    atr_stop_price,
    resolve_day_target,
)
from quant_etf_api.engine.base import EngineContext
from quant_etf_api.engine.config import (
    AtrStopConfig,
    FilterConfig,
    FilterRule,
    PortfolioConfig,
    RankConfig,
    RebalanceBandConfig,
    RebalanceConfig,
    RiskConfig,
    ScoreConfig,
    StrategyConfig,
    TradeRulesConfig,
)
from quant_etf_api.engine.context_builder import ContextBuilder
from quant_etf_api.engine.orchestrator import StrategyEngine
from quant_etf_api.engine.rank import DefaultRankEngine
from quant_etf_api.engine.trade_rules import apply_trade_rules
from quant_etf_api.factors.compute import FactorMatrix
from quant_etf_api.infra.db.models.core import BacktestRunModel
from quant_etf_api.services.backtest_service import BacktestService
from quant_etf_api.services.strategy_config_service import StrategyConfigService

_DAY = date(2025, 3, 3)


def _group(*rules: FilterRule, logic: str = "AND") -> FilterConfig:
    """构造规则组。"""
    return FilterConfig(logic=logic, rules=list(rules))


def _rules(**overrides: Any) -> TradeRulesConfig:
    """入场 sig > 0、离场 sig < 0 的进出场规则。"""
    fields: dict[str, Any] = {
        "entry": _group(FilterRule(factor="sig", op="gt", value=0)),
        "exit": _group(FilterRule(factor="sig", op="lt", value=0)),
    }
    fields.update(overrides)
    return TradeRulesConfig(**fields)


def _context(**fields: Any) -> EngineContext:
    """构造只含必要字段的引擎上下文。"""
    return EngineContext(trade_date=_DAY, universe=[], **fields)


# ── 1. 进出场阶段 ─────────────────────────────────────────────────────────


class TestApplyTradeRules:
    """持有状态决定适用入场还是离场规则。"""

    def test_keep_exit_and_entry(self) -> None:
        """持有资产不满足离场即保留（不再要求入场条件）；未持有资产须满足入场条件。"""
        factors = {
            ("A", "sig"): 0.0,  # 持有，未触发离场 → 保留
            ("B", "sig"): -1.0,  # 持有，触发离场
            ("C", "sig"): 1.0,  # 未持有，满足入场
            ("D", "sig"): 0.0,  # 未持有，不满足入场
        }
        context = _context(asset_factors=factors, current_holdings={"A": 0.4, "B": 0.4, "E": 0.2})
        scores = {"A": 1.0, "B": 2.0, "C": 3.0, "D": 4.0}
        outcome = apply_trade_rules(_rules(), scores, context)
        assert outcome.kept == {"A"}
        assert outcome.candidates == {"C"}
        # E 未通过评分 / 硬过滤（不在输入得分里）同样离场
        assert outcome.exited == {"B", "E"}
        assert outcome.scores == {"A": 1.0, "C": 3.0}

    def test_missing_factor_follows_missing_strategy(self) -> None:
        """因子缺失：fail 视为不满足，pass 视为满足。"""
        context = _context(asset_factors={}, current_holdings={"A": 0.5})
        failing = apply_trade_rules(_rules(), {"A": 1.0, "B": 1.0}, context)
        # 离场规则缺失按不满足 → 继续持有；入场规则缺失按不满足 → 不入场
        assert (failing.kept, failing.candidates) == ({"A"}, frozenset())
        passing = _rules(
            entry=_group(FilterRule(factor="sig", op="gt", value=0, missing_strategy="pass")),
            exit=_group(FilterRule(factor="sig", op="lt", value=0, missing_strategy="pass")),
        )
        outcome = apply_trade_rules(passing, {"A": 1.0, "B": 1.0}, context)
        assert (outcome.exited, outcome.candidates) == ({"A"}, {"B"})

    def test_compare_to_channel(self) -> None:
        """入场规则可与另一因子比较（收盘价突破通道上轨）。"""
        rules = _rules(
            entry=_group(FilterRule(factor="close", op="gt", compare_to="upper")),
            exit=None,
            atr_stop=AtrStopConfig(atr_factor="atr14"),
        )
        context = _context(
            asset_factors={
                ("A", "close"): 105.0,
                ("A", "upper"): 100.0,
                ("B", "close"): 95.0,
                ("B", "upper"): 100.0,
            },
            current_holdings=None,
        )
        outcome = apply_trade_rules(rules, {"A": 1.0, "B": 1.0}, context)
        assert outcome.candidates == {"A"}


# ── 2. 排名占位 ───────────────────────────────────────────────────────────


class TestRankKept:
    """继续持有的资产先占名额。"""

    def test_kept_takes_slots_first(self) -> None:
        """排第 4 的保留资产占位，剩余 1 个名额给第 1 名候选。"""
        scores = {"A": 9.0, "B": 8.0, "C": 7.0, "D": 6.0}
        ranked = DefaultRankEngine().rank(
            RankConfig(top_n=2), scores, _context(), kept=frozenset({"D"})
        )
        assert [r.index_code for r in ranked] == ["A", "D"]

    def test_kept_over_limit_keeps_best(self) -> None:
        """保留资产超过名额时按名次保留前若干个。"""
        scores = {"A": 9.0, "B": 8.0, "C": 7.0}
        ranked = DefaultRankEngine().rank(
            RankConfig(top_n=1), scores, _context(), kept=frozenset({"B", "C"})
        )
        assert [r.index_code for r in ranked] == ["B"]

    def test_bottom_n_counts_from_tail(self) -> None:
        """后 N 名模式从末尾起算名次。"""
        scores = {"A": 9.0, "B": 8.0, "C": 7.0}
        ranked = DefaultRankEngine().rank(
            RankConfig(bottom_n=2), scores, _context(), kept=frozenset({"A"})
        )
        assert {r.index_code for r in ranked} == {"A", "C"}


# ── 3. 增量合成 ───────────────────────────────────────────────────────────


class TestComposeSignalPositions:
    """非选股腿日只交易进出场变化的资产。"""

    def test_no_change_keeps_drifted_weights(self) -> None:
        """入选集合不变、风险腿未到期：等于现有持仓（不做再平衡）。"""
        result = compose_signal_positions(
            previous={"A": 0.55, "B": 0.45},
            chosen={"A", "B"},
            selection_target={"A": 0.5, "B": 0.5},
            timing_target_exposure=1.0,
            should_scale_risk=False,
        )
        assert result == {"A": 0.55, "B": 0.45}

    def test_exit_goes_to_cash(self) -> None:
        """离场资产转为现金，保留资产不加仓。"""
        result = compose_signal_positions(
            previous={"A": 0.5, "B": 0.5},
            chosen={"B"},
            selection_target={"B": 1.0},
            timing_target_exposure=1.0,
            should_scale_risk=False,
        )
        assert result == {"B": 0.5}

    def test_entry_trims_kept_proportionally(self) -> None:
        """入场按目标权重建仓，额度不足时保留资产等比压缩。"""
        result = compose_signal_positions(
            previous={"A": 0.6, "B": 0.4},
            chosen={"A", "B", "C"},
            selection_target={"A": 1 / 3, "B": 1 / 3, "C": 1 / 3},
            timing_target_exposure=1.0,
            should_scale_risk=False,
        )
        assert result["C"] == pytest.approx(1 / 3)
        assert result["A"] == pytest.approx(0.4)
        assert result["B"] == pytest.approx(0.8 / 3, abs=1e-4)

    def test_zero_target_weight_does_not_enter(self) -> None:
        """目标权重为 0（如择时目标仓位为 0）的候选不入场。"""
        result = compose_signal_positions(
            previous={},
            chosen={"A"},
            selection_target={"A": 0.0},
            timing_target_exposure=0.0,
            should_scale_risk=False,
        )
        assert result == {}

    def test_risk_leg_rescales(self) -> None:
        """风险腿同日到期时整体缩放到择时目标总仓位。"""
        result = compose_signal_positions(
            previous={"A": 0.4, "B": 0.4},
            chosen={"A", "B"},
            selection_target={"A": 0.25, "B": 0.25},
            timing_target_exposure=0.5,
            should_scale_risk=True,
        )
        assert sum(result.values()) == pytest.approx(0.5)


# ── 4. ATR 止损 ───────────────────────────────────────────────────────────


def _advance(
    state: RiskOverlayState,
    atr_stop: AtrStopConfig,
    start: float,
    end: float,
    atr: float | None = 5.0,
) -> RiskOverlayState:
    """推进一个只持有 A 的窗口。"""
    return advance_overlay_state(
        state,
        None,
        portfolio_return_pct=0.0,
        held={"A": 1.0},
        start_closes={"A": start},
        end_closes={"A": end},
        atr_stop=atr_stop,
        entry_atrs={"A": atr},
    )


class TestAtrStop:
    """固定 / 跟踪止损价与冷却。"""

    def test_stop_price(self) -> None:
        """固定模式从入场价起算，跟踪模式从最高收盘价起算。"""
        entry = (100.0, 5.0, 120.0)
        fixed = AtrStopConfig(atr_factor="atr14", multiple=2.0)
        trailing = AtrStopConfig(atr_factor="atr14", multiple=2.0, mode="trailing")
        assert atr_stop_price(entry, fixed) == pytest.approx(90.0)
        assert atr_stop_price(entry, trailing) == pytest.approx(110.0)

    def test_fixed_stop_triggers_with_cooldown(self) -> None:
        """首个持有窗口建档；收盘跌破入场价 − 2ATR 时清出并进入冷却。"""
        atr_stop = AtrStopConfig(atr_factor="atr14", multiple=2.0, cooldown_days=3)
        state = _advance(RiskOverlayState(), atr_stop, 100.0, 95.0)
        assert state.asset_entries == {"A": (100.0, 5.0, 100.0)}
        assert state.force_rebalance is False
        state = _advance(state, atr_stop, 95.0, 89.0)
        assert state.force_rebalance is True
        assert state.asset_cooldowns == {"A": 3}
        assert "A" not in state.asset_entries

    def test_trailing_stop_follows_high(self) -> None:
        """跟踪模式：最高收盘价抬升后，未跌破固定止损价也会触发。"""
        atr_stop = AtrStopConfig(atr_factor="atr14", multiple=2.0, mode="trailing")
        state = _advance(RiskOverlayState(), atr_stop, 100.0, 130.0)
        assert state.asset_entries["A"][2] == 130.0
        state = _advance(state, atr_stop, 130.0, 119.0)
        assert state.force_rebalance is True

    def test_missing_atr_defers_entry(self) -> None:
        """入场 ATR 缺失时不建档，顺延到下一个有 ATR 的持有窗口。"""
        atr_stop = AtrStopConfig(atr_factor="atr14")
        state = _advance(RiskOverlayState(), atr_stop, 100.0, 50.0, atr=None)
        assert state.asset_entries == {}
        assert state.force_rebalance is False
        state = _advance(state, atr_stop, 50.0, 49.0, atr=2.0)
        assert state.asset_entries == {"A": (50.0, 2.0, 50.0)}


# ── 5. 当日目标 ───────────────────────────────────────────────────────────


class TestSignalDayTarget:
    """进出场事件在非调仓日成交。"""

    def test_signal_event_trades_and_skips_band(self) -> None:
        """持有集合变化即成交，原因为 signal，且不被小额换手规则跳过。"""
        result = resolve_day_target(
            {"A": 0.5, "B": 0.02},
            legs_due=False,
            base={"A": 0.5},
            last_target={"A": 0.5},
            risk=None,
            band=RebalanceBandConfig(min_turnover=0.5),
            overlay_state=None,
            signal_driven=True,
        )
        assert (result.should_rebalance, result.reason) == (True, "signal")
        assert result.positions == {"A": 0.5, "B": 0.02}

    def test_no_change_no_trade(self) -> None:
        """持有集合不变时不成交，也不因权重漂移交易。"""
        result = resolve_day_target(
            {"A": 0.6},
            legs_due=False,
            base={"A": 0.6},
            last_target={"A": 0.5},
            risk=None,
            band=None,
            overlay_state=None,
            signal_driven=True,
        )
        assert (result.should_rebalance, result.reason) == (False, None)

    def test_cooldown_removal_is_not_repeated_event(self) -> None:
        """冷却中的资产已被移出时，不会每天触发空事件。"""
        state = RiskOverlayState(asset_cooldowns={"A": 2})
        result = resolve_day_target(
            {"B": 0.5},
            legs_due=False,
            base={"B": 0.5},
            last_target={"B": 0.5},
            risk=None,
            band=None,
            overlay_state=state,
            signal_driven=True,
        )
        assert result.should_rebalance is False


# ── 6. 回测主循环端到端 ───────────────────────────────────────────────────

_LOOP_DATES = [d for d in (_DAY + timedelta(days=i) for i in range(14)) if d.weekday() < 5][:8]


def _bar(close: float) -> SimpleNamespace:
    """构造全价相同的日线。"""
    return SimpleNamespace(close_price=close, open_price=close, high_price=close, low_price=close)


def _loop_service(
    closes: dict[str, list[float]], factors: dict[str, dict[str, list[float]]]
) -> BacktestService:
    """内存回测：按资产给定收盘价与逐日因子值。"""
    svc = BacktestService(db=mock.MagicMock())
    svc._ensure_market_scope_bars = mock.MagicMock()
    svc._get_lookback_days = mock.MagicMock(return_value=90)
    svc._write_index_results = mock.MagicMock(return_value=(0, 0))
    codes = sorted(closes)
    bars: dict[tuple[str, date], Any] = {}
    for code, series in closes.items():
        for day, close in zip(_LOOP_DATES, series):
            bars[(code, day)] = _bar(close)
    universe = [{"index_code": code, "name_cn": code, "category": "broad_index"} for code in codes]
    svc._prepare_backtest_data = mock.MagicMock(
        return_value=(universe, codes, list(_LOOP_DATES), bars, {}, {})
    )
    values: dict[date, dict[tuple[str, str], float]] = {}
    for i, day in enumerate(_LOOP_DATES):
        row = {(code, "val"): 1.0 for code in codes}
        for code, refs in factors.items():
            for ref, series in refs.items():
                row[(code, ref)] = series[i]
        values[day] = row
    svc._factor_provider = mock.MagicMock()
    svc._factor_provider.precompute_backtest_factors.return_value = FactorMatrix(values=values)
    svc._factor_provider.market_shape_refs.return_value = []
    svc._context_builder = ContextBuilder(mock.MagicMock(), factor_provider=svc._factor_provider)
    svc._engine = StrategyEngine()
    svc._backtest_repo = mock.MagicMock()
    return svc


def _loop_row() -> BacktestRunModel:
    """构造运行中的回测行（T+1 收盘成交）。"""
    return BacktestRunModel(
        backtest_id="bt-trade",
        strategy_id="trade",
        start_date=_LOOP_DATES[0],
        end_date=_LOOP_DATES[-1],
        universe_filter={"mode": "subset", "index_codes": ["A", "B"]},
        params={"_execution_model": "t_plus_1_close", "_data_quality_mode": "warn"},
        status="running",
    )


def _loop_config(trade_rules: TradeRulesConfig | None) -> StrategyConfig:
    """等权、Top 2、满仓、月度调仓（首日之后不再有日历调仓）。"""
    return StrategyConfig(
        strategy_id="trade",
        display_name="trade",
        score=ScoreConfig(factors={"val": 1.0}),
        rank=RankConfig(top_n=2),
        portfolio=PortfolioConfig(method="equal_weight", default_exposure=1.0),
        risk=RiskConfig(max_asset_weight=1.0),
        rebalance=RebalanceConfig.model_validate({"frequency": "monthly", "day_of_month": 3}),
        trade_rules=trade_rules,
    )


class TestLoopIntegration:
    """进出场在回测主循环里的时序。"""

    def test_entry_and_exit_on_non_calendar_days(self) -> None:
        """B 在第 3 个决策日入场、A 在第 5 个决策日离场，其间不交易。"""
        svc = _loop_service(
            {"A": [100.0] * 8, "B": [100.0] * 8},
            {
                "A": {"sig": [1, 1, 1, 0, -1, 0, 0, 0]},
                "B": {"sig": [0, 0, 1, 0, 0, 0, 0, 0]},
            },
        )
        outcome = svc._run_backtest_loop("bt-trade", _loop_row(), _loop_config(_rules()))
        # T+1 收盘成交：executions[i] 是第 i-1 个决策日的成交结果
        executions = [day.executed_positions for _d, day in outcome["executions"]]
        assert executions[1] == pytest.approx({"A": 1.0})
        assert executions[2] == pytest.approx({"A": 1.0})
        assert executions[3] == pytest.approx({"A": 0.5, "B": 0.5})
        assert executions[4] == pytest.approx({"A": 0.5, "B": 0.5})
        # A 离场转现金，B 不加仓
        assert executions[5] == pytest.approx({"B": 0.5})
        assert executions[-1] == pytest.approx({"B": 0.5})
        turnovers = [day.turnover for _d, day in outcome["executions"]]
        assert turnovers[2] == turnovers[4] == turnovers[6] == 0.0
        assert outcome["params"]["_trade_rules_model"] == "trade_rules_v1"

    def test_atr_stop_clears_position(self) -> None:
        """只在首日满足入场；收盘跌破入场价 − 2ATR 后清出，之后不再入场。"""
        rules = TradeRulesConfig(
            entry=_group(FilterRule(factor="sig", op="gt", value=0)),
            atr_stop=AtrStopConfig(atr_factor="atr14", multiple=2.0),
        )
        svc = _loop_service(
            {"A": [100, 100, 100, 80, 80, 80, 80, 80], "B": [100.0] * 8},
            {
                "A": {"sig": [1, 0, 0, 0, 0, 0, 0, 0], "atr14": [5.0] * 8},
                "B": {"sig": [0] * 8, "atr14": [5.0] * 8},
            },
        )
        outcome = svc._run_backtest_loop("bt-trade", _loop_row(), _loop_config(rules))
        executions = [day.executed_positions for _d, day in outcome["executions"]]
        # 入场条件之后不再成立，但没有离场规则：一直持有到止损。入场价 100（首个持有
        # 窗口起点）、止损价 90；第 4 个交易日收盘 80 触发，当日决策清出、T+1 收盘成交
        assert executions[2] == pytest.approx({"A": 1.0})
        assert executions[3] == pytest.approx({"A": 1.0})
        assert all("A" not in positions for positions in executions[4:])

    def test_live_plan_reports_stop_prices(self) -> None:
        """实时计划展示回放得到的持仓 ATR 止损价。"""
        from quant_etf_api.services.strategy_decision_service import _atr_stop_prices

        rules = _rules(atr_stop=AtrStopConfig(atr_factor="atr14", multiple=2.0, mode="trailing"))
        overlay = RiskOverlayState(asset_entries={"A": (100.0, 5.0, 120.0)})
        assert _atr_stop_prices(_loop_config(rules), overlay) == {"A": 110.0}
        assert _atr_stop_prices(_loop_config(_rules()), overlay) == {}

    def test_default_config_has_no_trade_rules_param(self) -> None:
        """未配置进出场规则时不写口径键。"""
        svc = _loop_service({"A": [100.0] * 8, "B": [100.0] * 8}, {})
        outcome = svc._run_backtest_loop("bt-trade", _loop_row(), _loop_config(None))
        assert "_trade_rules_model" not in outcome["params"]


# ── 7. 配置校验 ───────────────────────────────────────────────────────────


def _meta_row(factor_id: str, usage: list[str]) -> SimpleNamespace:
    """构造因子定义行替身。"""
    return SimpleNamespace(factor_id=factor_id, usage=usage)


def _service() -> StrategyConfigService:
    """返回已启用通道 / ATR / 收盘价模板的配置服务。"""
    rows = [
        _meta_row("return", ["score", "filter", "rank", "timing"]),
        _meta_row("close_price", ["timing", "filter"]),
        _meta_row("donchian_high", ["timing", "filter"]),
        _meta_row("donchian_low", ["timing", "filter"]),
        _meta_row("atr", ["timing", "filter"]),
    ]
    db = mock.MagicMock()
    db.query.return_value.filter.return_value.order_by.return_value.all.return_value = rows
    return StrategyConfigService(db=db)


def _donchian_config(**overrides: Any) -> dict[str, Any]:
    """唐奇安通道突破示例配置。"""
    config: dict[str, Any] = {
        "score": {"factors": {"return": 1.0}},
        "factor_aliases": {
            "dc_high_20": {"template_id": "donchian_high", "params": {"period": 20}},
            "dc_low_10": {"template_id": "donchian_low", "params": {"period": 10}},
            "atr_20": {"template_id": "atr", "params": {"period": 20}},
        },
        "rank": {"top_n": 3},
        "portfolio": {"method": "equal_weight"},
        "rebalance": {"frequency": "monthly", "day_of_month": 1},
        "trade_rules": {
            "entry": {"rules": [{"factor": "close_price", "op": "gt", "compare_to": "dc_high_20"}]},
            "exit": {"rules": [{"factor": "close_price", "op": "lt", "compare_to": "dc_low_10"}]},
            "atr_stop": {"atr_factor": "atr_20", "multiple": 2.0},
        },
    }
    config.update(overrides)
    return config


class TestConfig:
    """结构约束与服务校验。"""

    def test_structure_rules(self) -> None:
        """入场不能为空；离场与 ATR 止损至少一项；离场不能是空组。"""
        entry = _group(FilterRule(factor="sig", op="gt", value=0))
        with pytest.raises(ValidationError):
            TradeRulesConfig(entry=entry)
        with pytest.raises(ValidationError):
            TradeRulesConfig(entry=FilterConfig(), atr_stop=AtrStopConfig(atr_factor="atr14"))
        with pytest.raises(ValidationError):
            TradeRulesConfig(entry=entry, exit=FilterConfig())

    def test_needs_path_state(self) -> None:
        """配置进出场规则即需要路径状态。"""
        assert _loop_config(_rules()).needs_path_state is True
        assert _loop_config(None).needs_path_state is False

    def test_donchian_example_valid(self) -> None:
        """唐奇安通道示例配置通过校验。"""
        result = _service().validate_config(_donchian_config())
        assert result.valid, result.errors

    def test_buffer_conflict_rejected(self) -> None:
        """进出场规则不能与排名缓冲带同时使用。"""
        result = _service().validate_config(_donchian_config(rank={"top_n": 3, "buffer_n": 1}))
        assert not result.valid
        assert any("buffer_n" in e for e in result.errors)

    def test_atr_factor_must_be_atr_template(self) -> None:
        """ATR 止损因子必须引用 atr 模板。"""
        config = _donchian_config()
        config["trade_rules"]["atr_stop"]["atr_factor"] = "dc_low_10"
        result = _service().validate_config(config)
        assert not result.valid
        assert any("必须引用 atr 模板" in e for e in result.errors)

    def test_daily_rebalance_warns(self) -> None:
        """搭配每日调仓时给出告警。"""
        config = _donchian_config()
        del config["rebalance"]
        result = _service().validate_config(config)
        assert any("每日调仓" in w for w in result.warnings)
