"""批量回测提速单元测试：自动化回测不保存逐指数明细、按窗口分组共享缓存。"""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, timezone
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

from quant_etf_api import cli
from quant_etf_api.cli_pool import group_backtests_by_window, run_backtests_grouped
from quant_etf_api.schemas.backtest import BacktestCreateRequest
from quant_etf_api.services.backtest_service import (
    BacktestRunCaches,
    BacktestService,
    IndexDetailPrunedError,
)
from tests.unit.test_backtest_accounting_drift import (
    D0,
    D1,
    D2,
    D3,
    _bar,
    _config,
    _loop_service,
)


def _bars() -> dict[tuple[str, date], Any]:
    """a 每日 +10%。"""
    return {
        ("a", D0): _bar(100.0),
        ("a", D1): _bar(110.0),
        ("a", D2): _bar(121.0),
        ("a", D3): _bar(133.1),
    }


def _daily_signature(rows: list[Any]) -> list[tuple[Any, ...]]:
    """逐日结果的可比较签名。"""
    return [
        (r.trade_date, r.portfolio_return, r.cumulative_return, r.turnover, r.positions)
        for r in rows
    ]


class TestSkipIndexDetail:
    """自动化回测不保存逐指数明细。"""

    def test_create_marks_pruned_at_creation(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """skip_index_detail=True 时创建即把 index_detail_pruned_at 记为创建时间。"""
        svc = BacktestService(db=MagicMock())
        fake_config_svc = MagicMock()
        fake_config_svc.get_parsed_config.return_value = MagicMock(
            portfolio=MagicMock(), index_codes=[]
        )
        fake_config_svc.validate_parsed.return_value = SimpleNamespace(valid=True, errors=[])
        fake_config_svc.get_config.return_value = None
        monkeypatch.setattr(
            "quant_etf_api.services.backtest_service.StrategyConfigService",
            lambda db: fake_config_svc,
        )
        request = BacktestCreateRequest(
            strategy_id="s1", start_date=date(2024, 1, 1), end_date=date(2024, 12, 31)
        )

        svc.create_backtest(request, skip_index_detail=True)
        skipped = svc._db.add.call_args.args[0]
        svc.create_backtest(request)
        manual = svc._db.add.call_args.args[0]

        assert skipped.index_detail_pruned_at is not None
        assert skipped.index_detail_pruned_at == skipped.created_at
        assert "_skip_index_detail" not in (skipped.params or {})
        assert manual.index_detail_pruned_at is None

    def test_loop_skips_index_rows_but_results_identical(self) -> None:
        """跳过明细时不写逐指数行，逐日结果与汇总指标与完整落库逐位一致。"""
        dates = [D0, D1, D2, D3]
        full_svc, full_row, full_rows = _loop_service(dates, _bars())
        full_svc._run_backtest_loop("bt-drift", full_row, _config())

        skip_svc, skip_row, skip_rows = _loop_service(dates, _bars())
        skip_row.index_detail_pruned_at = datetime(2026, 12, 1, tzinfo=timezone.utc)
        skip_svc._run_backtest_loop("bt-drift", skip_row, _config())

        inserted = [
            item
            for call in skip_svc._backtest_repo.bulk_insert_index_results.call_args_list
            for item in call.args[0]
        ]
        assert inserted == []
        assert skip_svc._backtest_repo.add_index_result.call_count == 0
        assert _daily_signature(skip_rows) == _daily_signature(full_rows)
        assert (
            skip_svc._backtest_repo.mark_success.call_args.args[1]
            == full_svc._backtest_repo.mark_success.call_args.args[1]
        )

    def test_read_error_message_distinguishes_never_recorded(self) -> None:
        """创建即标记的回测报"不保存明细"，事后瘦身的报瘦身日期。"""
        created = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)
        svc = BacktestService(db=MagicMock())
        svc._backtest_repo = MagicMock()
        svc._backtest_repo.find_by_id.return_value = SimpleNamespace(
            status="success", params={}, created_at=created, index_detail_pruned_at=created
        )
        with pytest.raises(IndexDetailPrunedError, match="不保存逐指数明细"):
            svc.get_index_results("bt")
        svc._backtest_repo.find_by_id.return_value = SimpleNamespace(
            status="success",
            params={},
            created_at=created,
            index_detail_pruned_at=datetime(2026, 12, 5, tzinfo=timezone.utc),
        )
        with pytest.raises(IndexDetailPrunedError, match="2026-12-05"):
            svc.get_attribution("bt")


class TestSharedCacheEquivalence:
    """同进程共享缓存顺序执行与各自独立执行结果一致。"""

    def test_shared_cache_matches_independent_runs(self) -> None:
        """两条回测共享一个缓存时，第二条命中缓存且结果与独立执行逐位一致。"""
        dates = [D0, D1, D2, D3]
        alone_svc, alone_row, alone_rows = _loop_service(dates, _bars())
        alone_svc._run_backtest_loop("bt-drift", alone_row, _config())

        caches = BacktestRunCaches()
        first_svc, first_row, _ = _loop_service(dates, _bars())
        first_svc._run_backtest_loop("bt-drift", first_row, _config(), caches=caches)
        second_svc, second_row, second_rows = _loop_service(dates, _bars())
        second_svc._run_backtest_loop("bt-drift", second_row, _config(), caches=caches)

        # 第二条命中因子缓存，不再重算
        second_svc._factor_provider.precompute_backtest_factors.assert_not_called()
        assert _daily_signature(second_rows) == _daily_signature(alone_rows)

    def test_failure_discards_caches(self) -> None:
        """回测失败回滚后丢弃共享缓存，避免后续回测读到已过期的 ORM 对象。"""
        svc = BacktestService(db=MagicMock())
        svc._backtest_repo = MagicMock()
        svc._backtest_repo.find_by_id.side_effect = RuntimeError("boom")
        caches = BacktestRunCaches(data={"k": ()}, factors={})
        svc.run_backtest("bt", caches=caches)
        assert caches.data == {}


class TestGroupByWindow:
    """按窗口分组与切块。"""

    def test_groups_by_window_when_enough_groups(self) -> None:
        """组数不少于并发度时不切块，同窗口回测进同一组。"""
        keys = {"b1": "w1", "c1": "w1", "b2": "w2", "c2": "w2"}
        groups = group_backtests_by_window(["b1", "c1", "b2", "c2"], keys, workers=2)
        assert sorted(map(sorted, groups)) == [["b1", "c1"], ["b2", "c2"]]

    def test_splits_to_fill_workers(self) -> None:
        """组数少于并发度时按比例切块，每个回测恰好出现一次。"""
        ids = [f"v{i}" for i in range(12)]
        keys = {bid: ("w1" if i < 8 else "w2") for i, bid in enumerate(ids)}
        groups = group_backtests_by_window(ids, keys, workers=6)
        assert len(groups) >= 5
        flat = [bid for group in groups for bid in group]
        assert sorted(flat) == sorted(ids)
        for group in groups:
            assert len({keys[bid] for bid in group}) == 1

    def test_missing_key_runs_alone(self) -> None:
        """取不到窗口键的回测单独成组。"""
        groups = group_backtests_by_window(["a", "b"], {"a": "w"}, workers=1)
        assert sorted(map(sorted, groups)) == [["a"], ["b"]]

    def test_grouped_outcome_maps_back_to_backtests(self) -> None:
        """一组子进程的退出码映射回组内每条回测。"""
        script = "import sys; raise SystemExit(3 if 'bad' in sys.argv else 0)"
        outcome = run_backtests_grouped(
            ["ok1", "ok2", "bad"],
            {"ok1": "w1", "ok2": "w1", "bad": "w2"},
            workers=2,
            prefix=[sys.executable, "-c", script],
        )
        assert sorted(outcome.succeeded) == ["ok1", "ok2"]
        assert outcome.failed == [("bad", 3)]


class TestExecuteMany:
    """``backtest execute`` 多个 ID 在同一进程共享缓存。"""

    def test_shares_cache_and_skips_non_pending(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """pending 的回测共享同一缓存执行，非 pending 按 --only-pending 跳过。"""
        svc = MagicMock()
        status = {"p1": "pending", "p2": "pending", "done": "success"}

        def _detail(backtest_id: str) -> SimpleNamespace:
            return SimpleNamespace(status=status[backtest_id], metrics=None)

        def _run(backtest_id: str, require_pending: bool, caches: Any) -> None:
            status[backtest_id] = "success"

        svc.get_backtest.side_effect = _detail
        svc.run_backtest.side_effect = _run
        args = argparse.Namespace(only_pending=True, no_json=False)

        cli._execute_backtests(svc, ["p1", "done", "p2"], args)

        calls = svc.run_backtest.call_args_list
        assert [c.args[0] for c in calls] == ["p1", "p2"]
        assert calls[0].kwargs["caches"] is calls[1].kwargs["caches"]
        assert '"executed": false' in capsys.readouterr().out

    def test_failure_exits_nonzero(self) -> None:
        """任一回测未成功则退出码为 1。"""
        svc = MagicMock()
        svc.get_backtest.side_effect = [
            SimpleNamespace(status="pending", metrics=None),
            SimpleNamespace(status="failed", metrics=None),
        ]
        args = argparse.Namespace(only_pending=True, no_json=True)
        with pytest.raises(SystemExit) as exc:
            cli._execute_backtests(svc, ["p1"], args)
        assert exc.value.code == 1
