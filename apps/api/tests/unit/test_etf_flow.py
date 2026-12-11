"""宽基 ETF 资金指标（国家队动向代理）测试：净申购计算、锚点、持仓估算、波段、同步编排与分析服务。"""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any
from unittest import mock

import pytest

from quant_etf_api.domain.market_data.etf_flow import (
    BROAD_ETFS,
    EtfHolderStructure,
    anchor_values,
    close_on_or_before,
    compute_flow_points,
    coverage_gaps,
    cumulative,
    estimate_institutional,
    latest_due_period,
    map_anchor_days,
    zigzag_waves,
)
from quant_etf_api.domain.market_data.indicators import (
    GROUP_EPOCH,
    MARKET_INDICATORS,
    codes_of_group,
)
from quant_etf_api.infra.clients.fund_holder_client import parse_holder_structure
from quant_etf_api.services.etf_holder_service import EtfHolderService
from quant_etf_api.services.market_indicator_service import MarketIndicatorService
from quant_etf_api.services.national_team_service import NationalTeamService

_D1, _D2, _D3, _D4, _D5, _D6 = (date(2025, 3, d) for d in (3, 4, 5, 6, 7, 10))
_DAYS = [_D1, _D2, _D3, _D4, _D5, _D6]
_HS300_A, _HS300_B, _SZ50 = "510300.SH", "510310.SH", "510050.SH"


def _values(points: list[Any]) -> dict[tuple[str, date], float]:
    """观测点 → {(指标代码, 交易日): 值}。"""
    return {(p.indicator_code, p.trade_date): p.value for p in points}


class TestComputeFlowPoints:
    """单日净申购与份额市值。"""

    def test_flow_is_share_change_times_close(self) -> None:
        """净申购 = (份额 − 上一份额) × 收盘 / 1e4（万份 × 元 → 亿元），分组与合计都出值。"""
        shares = {
            _HS300_A: {_D1: 100_000.0, _D2: 110_000.0},
            _SZ50: {_D1: 50_000.0, _D2: 45_000.0},
        }
        closes = {_HS300_A: {_D1: 4.0, _D2: 4.0}, _SZ50: {_D1: 3.0, _D2: 3.0}}
        values = _values(compute_flow_points(shares, closes, [_D1, _D2], _D2))
        assert values[("etf_flow_hs300", _D2)] == pytest.approx(4.0)
        assert values[("etf_flow_sz50", _D2)] == pytest.approx(-1.5)
        assert values[("etf_flow_total", _D2)] == pytest.approx(2.5)
        assert values[("etf_mv_total", _D2)] == pytest.approx(44.0 + 13.5)
        # 起点之前的交易日只作基准，不输出
        assert ("etf_flow_total", _D1) not in values

    def test_first_observation_baseline_vs_listing(self) -> None:
        """窗口起点已存在的 ETF 首个观测不计流入；窗口内上市的首日份额全部计为流入。"""
        shares = {_HS300_A: {_D1: 100_000.0, _D2: 100_000.0}, _HS300_B: {_D2: 20_000.0}}
        closes = {_HS300_A: {_D1: 4.0, _D2: 4.0}, _HS300_B: {_D2: 5.0}}
        values = _values(
            compute_flow_points(
                shares, closes, [_D1, _D2], _D1, listed_in_window=frozenset({_HS300_B})
            )
        )
        assert values[("etf_flow_hs300", _D1)] == pytest.approx(0.0)
        assert values[("etf_flow_hs300", _D2)] == pytest.approx(10.0)

    def test_old_gap_carries_forward_and_conserves_total(self) -> None:
        """较早的份额缺口按上一可得份额结转：缺口日市值用旧份额，次日净申购补齐，累计守恒。"""
        shares = {
            _HS300_A: {_D1: 100.0, _D3: 300.0, _D4: 300.0, _D5: 300.0, _D6: 300.0},
            _SZ50: {day: 1.0 for day in _DAYS},
        }
        closes = {code: {day: 10.0 for day in _DAYS} for code in shares}
        values = _values(compute_flow_points(shares, closes, _DAYS, _D2))
        assert values[("etf_flow_hs300", _D2)] == pytest.approx(0.0)
        assert values[("etf_mv_hs300", _D2)] == pytest.approx(100.0 * 10 / 1e4)
        assert values[("etf_flow_hs300", _D3)] == pytest.approx(200.0 * 10 / 1e4)

    def test_recent_incomplete_day_not_emitted(self) -> None:
        """最近几个交易日有已上市 ETF 缺份额时该日不出值，等待下次同步补齐。"""
        shares = {
            _HS300_A: {day: 100.0 for day in _DAYS},
            _SZ50: {day: 100.0 for day in _DAYS[:-1]},
        }
        closes = {code: {day: 1.0 for day in _DAYS} for code in shares}
        values = _values(compute_flow_points(shares, closes, _DAYS, _D2))
        assert ("etf_flow_total", _D5) in values
        assert ("etf_flow_total", _D6) not in values

    def test_share_merge_with_lagged_price_is_not_flow(self) -> None:
        """份额合并（份额先减半、次日价格翻倍）不计净申购，份额市值连续。"""
        shares = {
            _HS300_A: {_D1: 1000.0, _D2: 1000.0, _D3: 500.0, _D4: 500.0, _D5: 510.0, _D6: 510.0}
        }
        closes = {_HS300_A: {_D1: 2.0, _D2: 2.0, _D3: 2.0, _D4: 4.0, _D5: 4.0, _D6: 4.0}}
        values = _values(compute_flow_points(shares, closes, _DAYS, _D2))
        assert values[("etf_flow_hs300", _D3)] == pytest.approx(0.0)
        assert values[("etf_flow_hs300", _D4)] == pytest.approx(0.0)
        assert values[("etf_mv_hs300", _D3)] == pytest.approx(1000.0 * 2 / 1e4)
        assert values[("etf_mv_hs300", _D4)] == pytest.approx(500.0 * 4 / 1e4)
        # 合并后的真实申购照常按新单位计算
        assert values[("etf_flow_hs300", _D5)] == pytest.approx(10.0 * 4 / 1e4)

    def test_large_creation_without_price_jump_is_flow(self) -> None:
        """份额翻倍但价格不变是真实申购，照常计入。"""
        shares = {_HS300_A: {_D1: 100.0, _D2: 100.0, _D3: 230.0, _D4: 230.0, _D5: 230.0}}
        closes = {_HS300_A: {day: 4.0 for day in _DAYS[:5]}}
        values = _values(compute_flow_points(shares, closes, _DAYS[:5], _D2))
        assert values[("etf_flow_hs300", _D3)] == pytest.approx(130.0 * 4 / 1e4)

    def test_unconfirmed_share_jump_waits(self) -> None:
        """份额大幅跳变后收盘观测不足两个时，从跳变日起暂不出值，等确认后再写入。"""
        shares = {_HS300_A: {_D1: 100.0, _D2: 100.0, _D3: 100.0, _D4: 100.0, _D5: 50.0}}
        closes = {_HS300_A: {day: 4.0 for day in _DAYS[:5]}}
        values = _values(compute_flow_points(shares, closes, _DAYS[:5], _D2))
        assert ("etf_flow_total", _D4) in values
        assert ("etf_flow_total", _D5) not in values

    def test_day_without_any_share_skipped(self) -> None:
        """当日篮子全无份额（上游未发布）时不出值。"""
        shares = {_HS300_A: {_D1: 100.0}}
        closes = {_HS300_A: {_D1: 1.0, _D2: 1.0}}
        assert compute_flow_points(shares, closes, [_D1, _D2], _D2) == []


class TestAnchorsAndEstimate:
    """半年度锚点与机构持有量估算。"""

    def test_anchor_values_sum_by_bucket(self) -> None:
        """机构持有市值 = 比例 × 总份额（亿份）× 期末收盘，按分组与合计加总；缺收盘的行跳过。"""
        period = date(2025, 6, 30)
        rows = [
            EtfHolderStructure(_HS300_A, period, 0.8, 100.0, 4.0, "eastmoney"),
            EtfHolderStructure(_HS300_B, period, 0.5, 10.0, 5.0, "eastmoney"),
            EtfHolderStructure(_SZ50, period, 0.9, 10.0, None, "eastmoney"),
            EtfHolderStructure("000000.SH", period, 1.0, 1.0, 1.0, "eastmoney"),
        ]
        values = anchor_values(rows)
        assert values["hs300"] == [(period, pytest.approx(345.0))]
        assert values["total"] == [(period, pytest.approx(345.0))]
        assert "sz50" not in values

    def test_map_anchor_days(self) -> None:
        """报告期末落在周末时映射到之前最近的交易日；序列尚未覆盖的锚点丢弃。"""
        anchors = [(date(2024, 6, 30), 1.0), (date(2025, 12, 31), 2.0)]
        mapped = map_anchor_days(anchors, [date(2024, 6, 28), date(2024, 7, 1)])
        assert mapped == [(date(2024, 6, 30), date(2024, 6, 28), 1.0)]

    def test_estimate_institutional(self) -> None:
        """非机构部分随价格漂移，锚点后的净申购全部计入机构；锚点前为 None。"""
        mv = [(_D1, 100.0), (_D2, 100.0), (_D3, 120.0), (_D4, 110.0)]
        flows = [(_D1, 0.0), (_D2, 0.0), (_D3, 10.0), (_D4, 0.0)]
        est = dict(estimate_institutional(mv, flows, [(_D2, 60.0)]))
        assert est[_D1] is None
        assert est[_D2] == pytest.approx(60.0)
        # R = (120 − 10) / 100 = 1.1，非机构 40 × 1.1 = 44，机构 = 120 − 44
        assert est[_D3] == pytest.approx(76.0)
        # R = (110 − 10) / 100 = 1.0，非机构 40
        assert est[_D4] == pytest.approx(70.0)

    def test_estimate_clipped_to_market_value(self) -> None:
        """估算截断在 [0, 市值]。"""
        mv = [(_D1, 100.0), (_D2, 10.0)]
        flows = [(_D1, 0.0), (_D2, -90.0)]
        est = dict(estimate_institutional(mv, flows, [(_D1, 5.0)]))
        # 赎回 90 超过机构持有 5，估算落到下限 0
        assert est[_D2] == pytest.approx(0.0)
        flows_up = [(_D1, 0.0), (_D2, 200.0)]
        assert dict(estimate_institutional([(_D1, 100.0), (_D2, 300.0)], flows_up, [(_D1, 90.0)]))[
            _D2
        ] == pytest.approx(290.0)

    @pytest.mark.parametrize(
        ("today", "expected"),
        [
            (date(2026, 12, 8), date(2026, 6, 30)),
            (date(2026, 9, 1), date(2026, 6, 30)),
            (date(2026, 8, 31), date(2025, 12, 31)),
            (date(2026, 4, 1), date(2025, 12, 31)),
            (date(2026, 3, 31), date(2025, 6, 30)),
        ],
    )
    def test_latest_due_period(self, today: date, expected: date) -> None:
        """年报 3 月底、半年报 8 月底前披露完毕。"""
        assert latest_due_period(today) == expected

    def test_close_on_or_before(self) -> None:
        """取不晚于目标日的最近收盘。"""
        closes = {date(2024, 6, 28): 3.5, date(2024, 7, 1): 3.6}
        assert close_on_or_before(date(2024, 6, 30), closes) == 3.5
        assert close_on_or_before(date(2024, 6, 1), closes) is None


class TestZigzag:
    """累计净申购波段。"""

    def test_waves_with_in_progress_tail(self) -> None:
        """摆动达到阈值才确认拐点，末段从最后拐点延伸到序列末尾。"""
        values = [0, 300, 1000, 900, 400, 450, 1500, 1400]
        series = cumulative([(date(2025, 1, i + 1), float(v)) for i, v in enumerate(values)])
        series = [(day, float(v)) for (day, _), v in zip(series, values, strict=True)]
        waves = zigzag_waves(series, 500)
        changes = [round(wave.change) for wave in waves]
        assert changes == [1000, -600, 1100, -100]
        assert waves[0].end_date == date(2025, 1, 3)

    def test_small_moves_single_wave(self) -> None:
        """全程未达阈值时只有一段（起点到终点）。"""
        series = [(date(2025, 1, 1), 0.0), (date(2025, 1, 2), 50.0), (date(2025, 1, 3), 20.0)]
        waves = zigzag_waves(series, 100)
        assert len(waves) == 1
        assert waves[0].change == pytest.approx(20.0)

    def test_invalid_threshold(self) -> None:
        """阈值必须为正。"""
        with pytest.raises(ValueError):
            zigzag_waves([(date(2025, 1, 1), 0.0)], 0)

    def test_cumulative(self) -> None:
        """累计以首日为起点累加。"""
        assert cumulative([(_D1, 1.0), (_D2, -3.0)]) == [(_D1, 1.0), (_D2, -2.0)]


class TestHolderParsing:
    """东方财富持有人结构解析。"""

    def test_parse_rows(self) -> None:
        """解析比例与份额，跳过总份额为 --- 的行，按报告期升序。"""
        html = (
            "var apidata={content:\"<table class='w782 comm cyrjg'><thead><tr><th>公告日期</th>"
            "</tr></thead><tbody>"
            "<tr><td>2026-06-30</td><td class='tor'>61.65%</td><td class='tor'>32.95%</td>"
            "<td class='tor'>5.40%</td><td class='tor'>189.15</td></tr>"
            "<tr><td>2025-12-31</td><td class='tor'>90.27%</td><td class='tor'>8.98%</td>"
            "<td class='tor'>0.75%</td><td class='tor'>888.30</td></tr>"
            "<tr><td>2012-05-21</td><td class='tor'>82.64%</td><td class='tor'>17.36%</td>"
            "<td class='tor'>0.00%</td><td class='tor'>---</td></tr>"
            '</tbody></table>"}'
        )
        rows = parse_holder_structure(_HS300_A, html)
        assert [row.period_end for row in rows] == [date(2025, 12, 31), date(2026, 6, 30)]
        assert rows[0].inst_ratio == pytest.approx(0.9027)
        assert rows[1].total_share == pytest.approx(189.15)
        assert rows[1].period_close is None


class TestIndicatorRegistry:
    """market_indicator 代码表登记。"""

    def test_etf_flow_group(self) -> None:
        """etf_flow 分组含合计与 7 个分组的净申购、份额市值。"""
        codes = set(codes_of_group("etf_flow"))
        assert {"etf_flow_total", "etf_mv_total", "etf_flow_hs300", "etf_mv_a500"} <= codes
        assert len(codes) == 16
        assert MARKET_INDICATORS["etf_flow_total"][1] == "亿元"
        assert GROUP_EPOCH["etf_flow"] == date(2015, 1, 1)

    def test_basket_buckets_known(self) -> None:
        """篮子成员都落在已登记的分组里。"""
        assert {f"etf_flow_{bucket}" for bucket in BROAD_ETFS.values()} <= set(MARKET_INDICATORS)


class TestEtfFlowSync:
    """market_indicator 同步里的 etf_flow 分组。"""

    def test_fetch_uses_base_lookback_and_listing(self) -> None:
        """起点前多拉基准交易日；上市日晚于窗口首日的 ETF 计入窗口内上市。"""
        tushare = mock.MagicMock()
        tushare.fetch_etf_list_dates.return_value = {_HS300_A: date(2012, 5, 28), _HS300_B: _D2}
        tushare.fetch_etf_shares.side_effect = lambda code, start, end: (
            {_D1: 100.0, _D2: 100.0}
            if code == _HS300_A
            else {_D2: 50.0}
            if code == _HS300_B
            else {}
        )
        tushare.fetch_etf_closes.side_effect = lambda code, start, end: {_D1: 2.0, _D2: 2.0}
        svc = MarketIndicatorService(
            mock.MagicMock(), tushare_client=tushare, akshare_client=mock.MagicMock()
        )
        with mock.patch(
            "quant_etf_api.services.market_indicator_service.load_db_trading_days",
            return_value={_D1, _D2, date(2025, 3, 11)},
        ):
            points = svc._fetch("etf_flow", _D2, _D2)
        values = _values(points)
        assert values[("etf_flow_hs300", _D2)] == pytest.approx(50.0 * 2 / 1e4)
        first_call = tushare.fetch_etf_shares.call_args_list[0]
        assert first_call.args[1] == _D1

    def test_empty_calendar_raises(self) -> None:
        """本地交易日历为空时报错，不写入任何数据。"""
        svc = MarketIndicatorService(
            mock.MagicMock(), tushare_client=mock.MagicMock(), akshare_client=mock.MagicMock()
        )
        with mock.patch(
            "quant_etf_api.services.market_indicator_service.load_db_trading_days",
            return_value=None,
        ):
            with pytest.raises(Exception, match="交易日历"):
                svc._fetch("etf_flow", _D1, _D2)

    def test_coverage_gaps_by_year(self) -> None:
        """按自然年统计覆盖率：不足 90% 的年份列出，上市前与过短区段不检查。"""
        days_2018 = [date(2018, 1, 1) + timedelta(days=i) for i in range(40)]
        days_2019 = [date(2019, 1, 1) + timedelta(days=i) for i in range(10)]
        trade_days = days_2018 + days_2019
        assert coverage_gaps(days_2018[:30], trade_days, date(2018, 1, 1)) == [(2018, 40, 30)]
        assert coverage_gaps(days_2018[:37], trade_days, date(2018, 1, 1)) == []
        assert coverage_gaps(days_2018[20:], trade_days, days_2018[20]) == []

    def test_upstream_gap_fails_group(self) -> None:
        """某只 ETF 整年缺份额时整组报错不写入，避免把缺口期申赎错记到恢复日。"""
        trade_days = [date(2018, 1, 1) + timedelta(days=i) for i in range(40)]
        tushare = mock.MagicMock()
        tushare.fetch_etf_list_dates.return_value = {code: date(2012, 5, 28) for code in BROAD_ETFS}
        tushare.fetch_etf_shares.side_effect = lambda code, start, end: (
            {} if code == _HS300_A else {day: 100.0 for day in trade_days}
        )
        tushare.fetch_etf_closes.side_effect = lambda code, start, end: {
            day: 2.0 for day in trade_days
        }
        svc = MarketIndicatorService(
            mock.MagicMock(), tushare_client=tushare, akshare_client=mock.MagicMock()
        )
        with mock.patch(
            "quant_etf_api.services.market_indicator_service.load_db_trading_days",
            return_value=set(trade_days),
        ):
            with pytest.raises(RuntimeError, match=f"{_HS300_A} 2018 年份额"):
                svc._fetch("etf_flow", trade_days[0], trade_days[-1])


class TestEtfHolderService:
    """持有人结构同步编排。"""

    def _service(self) -> EtfHolderService:
        holder = mock.MagicMock()
        tushare = mock.MagicMock()
        svc = EtfHolderService(mock.MagicMock(), holder_client=holder, tushare_client=tushare)
        svc._repo = mock.MagicMock()
        svc._repo.upsert.side_effect = lambda rows, overwrite: len(list(rows))
        return svc

    def test_incremental_skips_existing_and_fills_close(self) -> None:
        """增量只补未入库报告期，并补齐不晚于报告期末的最近收盘价。"""
        svc = self._service()
        svc._repo.periods_by_code.return_value = {_HS300_A: {date(2025, 12, 31)}}
        svc._holder.fetch_holder_structure.return_value = [
            EtfHolderStructure(_HS300_A, date(2025, 12, 31), 0.9, 888.3, None, "eastmoney"),
            EtfHolderStructure(_HS300_A, date(2026, 6, 30), 0.6, 189.2, None, "eastmoney"),
        ]
        svc._tushare.fetch_etf_closes.return_value = {date(2026, 6, 30): 5.02}
        result = svc.sync(date(2026, 12, 8), partition_key=_HS300_A)
        assert result["records"] == 1
        written = list(svc._repo.upsert.call_args.args[0])
        assert [row.period_end for row in written] == [date(2026, 6, 30)]
        assert written[0].period_close == pytest.approx(5.02)

    def test_establishment_row_skipped(self) -> None:
        """基金成立日那一行不是定期报告、没有收盘价，不入库也不报错。"""
        svc = self._service()
        svc._repo.periods_by_code.return_value = {}
        svc._holder.fetch_holder_structure.return_value = [
            EtfHolderStructure("512100.SH", date(2016, 10, 28), 0.7, 20.0, None, "eastmoney"),
            EtfHolderStructure("512100.SH", date(2016, 12, 31), 0.6, 25.0, None, "eastmoney"),
        ]
        svc._tushare.fetch_etf_closes.return_value = {date(2016, 12, 30): 2.1}
        result = svc.sync(date(2026, 12, 8), partition_key="512100.SH")
        assert result["errors"] == []
        written = list(svc._repo.upsert.call_args.args[0])
        assert [row.period_end for row in written] == [date(2016, 12, 31)]
        assert written[0].period_close == pytest.approx(2.1)

    def test_failure_isolated(self) -> None:
        """单只 ETF 失败只记错误，其余照常同步。"""
        svc = self._service()
        svc._repo.periods_by_code.return_value = {}

        def fetch(code: str) -> list[EtfHolderStructure]:
            if code == _HS300_A:
                raise RuntimeError("down")
            return []

        svc._holder.fetch_holder_structure.side_effect = fetch
        result = svc.sync(date(2026, 12, 8))
        assert result["errors"][0].startswith(f"{_HS300_A}:")
        assert svc._holder.fetch_holder_structure.call_count == len(BROAD_ETFS)

    def test_unknown_partition_rejected(self) -> None:
        """不在篮子里的代码被拒绝。"""
        with pytest.raises(ValueError):
            self._service().sync(date(2026, 12, 8), partition_key="000001.SH")


class TestNationalTeamService:
    """只读分析服务。"""

    def _service(self, series: dict[str, list[tuple[date, float]]]) -> NationalTeamService:
        svc = NationalTeamService(mock.MagicMock())
        svc._indicators = mock.MagicMock()
        svc._indicators.find_series.side_effect = lambda code, start, end: [
            (day, value) for day, value in series.get(code, []) if start <= day <= end
        ]
        svc._holders = mock.MagicMock()
        svc._holders.find_all.return_value = [
            EtfHolderStructure(_HS300_A, _D2, 0.5, 10.0, 10.0, "eastmoney")
        ]
        svc._bars = mock.MagicMock()
        svc._bars.find_by_code_date_range.return_value = [
            SimpleNamespace(trade_date=day, close_price=4000.0) for day in _DAYS
        ]
        return svc

    def test_holdings_summary_waves_and_estimate(self) -> None:
        """累计、巅峰、距巅峰、波段与锚点估算一并返回。"""
        flows = [(_D1, 0.0), (_D2, 600.0), (_D3, 100.0), (_D4, -800.0), (_D5, 50.0)]
        mv = [(_D1, 1000.0), (_D2, 1600.0), (_D3, 1700.0), (_D4, 900.0), (_D5, 950.0)]
        svc = self._service({"etf_flow_total": flows, "etf_mv_total": mv, "etf_flow_hs300": flows})
        result = svc.holdings(threshold=500)
        summary = result["summary"]
        assert summary["cumulative_peak"] == pytest.approx(700.0)
        assert summary["cumulative_peak_date"] == _D3
        assert summary["from_peak"] == pytest.approx(-750.0)
        assert [round(w["change"]) for w in result["waves"]] == [700, -800, 50]
        assert result["anchors"][0]["inst_mv"] == pytest.approx(50.0)
        assert result["series"][0]["est_inst"] is None
        assert result["series"][1]["est_inst"] == pytest.approx(50.0)
        assert result["series"][1]["bucket_flows"]["hs300"] == pytest.approx(600.0)

    def test_window_start_resets_cumulative(self) -> None:
        """累计净申购以区间首日为 0 起点。"""
        flows = [(_D1, 100.0), (_D2, 200.0), (_D3, 300.0)]
        mv = [(_D1, 1000.0), (_D2, 1000.0), (_D3, 1000.0)]
        svc = self._service({"etf_flow_total": flows, "etf_mv_total": mv})
        result = svc.holdings(start=_D2)
        assert [p["cumulative"] for p in result["series"]] == [200.0, 500.0]

    def test_empty_and_invalid(self) -> None:
        """无数据时 summary 为 None；未知分组、非正阈值、起止颠倒报 ValueError。"""
        svc = self._service({})
        assert svc.holdings()["summary"] is None
        for kwargs in ({"bucket": "nope"}, {"threshold": 0}, {"start": _D2, "end": _D1}):
            with pytest.raises(ValueError):
                svc.holdings(**kwargs)

    def test_daily_snapshot(self) -> None:
        """日报摘要：报告日有观测才输出，含 1/5/20 日净申购与单日百分位。"""
        flows = [(day, float(i)) for i, day in enumerate(_DAYS)]
        mv = [(day, 1000.0) for day in _DAYS]
        svc = self._service({"etf_flow_total": flows, "etf_mv_total": mv})
        snapshot = svc.daily_snapshot(_D6)
        assert snapshot is not None
        total = snapshot["items"][0]
        assert total["key"] == "total"
        assert total["flow_1d"] == pytest.approx(5.0)
        assert total["flow_5d"] == pytest.approx(15.0)
        assert total["flow_20d"] is None
        assert snapshot["total_1d_percentile"] == pytest.approx(500 / 6, abs=0.1)
        assert snapshot["trade_date"] == _D6.isoformat()
        assert svc.daily_snapshot(date(2025, 3, 11)) is None

    def test_daily_snapshot_accepts_previous_trade_date(self) -> None:
        """份额次日才发布：报告日没有观测时接受上一交易日，截至日写在 trade_date。"""
        report_date = date(2025, 3, 11)
        flows = [(day, float(i)) for i, day in enumerate(_DAYS)]
        mv = [(day, 1000.0) for day in _DAYS]
        hs300 = [(day, 1.0) for day in _DAYS[:-1]]
        svc = self._service({"etf_flow_total": flows, "etf_mv_total": mv, "etf_flow_hs300": hs300})
        snapshot = svc.daily_snapshot(report_date, _D6)
        assert snapshot is not None
        assert snapshot["trade_date"] == _D6.isoformat()
        total = snapshot["items"][0]
        assert total["flow_1d"] == pytest.approx(5.0)
        assert total["flow_5d"] == pytest.approx(15.0)
        # 分组明细也要截至同一天，没跟上的分组不列出
        assert [item["key"] for item in snapshot["items"]] == ["total"]
        # 最新观测早于上一交易日时整块为空
        assert svc.daily_snapshot(date(2025, 3, 12), report_date) is None

    def test_disclosed_by_drops_undisclosed_anchors(self) -> None:
        """日报口径只用报告日前已过披露期限的锚点，复盘视图使用全部锚点。"""
        flows = [(day, 10.0) for day in _DAYS]
        mv = [(day, 1000.0) for day in _DAYS]
        svc = self._service({"etf_flow_total": flows, "etf_mv_total": mv})
        assert svc.holdings()["anchors"]
        # 2025-03-10 时最近已到期的报告期是 2024-06-30，2025-03-04 的锚点尚未披露
        limited = svc.holdings(disclosed_by=_D6)
        assert limited["anchors"] == []
        assert all(p["est_inst"] is None for p in limited["series"])
        snapshot = svc.daily_snapshot(_D6)
        assert snapshot is not None
        assert snapshot["est_inst"] is None
        assert snapshot["latest_anchor_period"] is None
