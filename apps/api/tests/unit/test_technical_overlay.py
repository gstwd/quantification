"""指数 K 线技术结构叠加：服务只读编排与 HTTP 语义（200 / 404 / 422）。"""

from __future__ import annotations

import math
import random
from collections.abc import Iterator
from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from quant_etf_api.api.deps import get_db
from quant_etf_api.domain.technical.overlay import OverlayParams
from quant_etf_api.infra.db.repositories.index_daily_bar import IndexDailyBarRepository
from quant_etf_api.main import app
from quant_etf_api.services.technical_overlay_service import (
    TechnicalOverlayError,
    TechnicalOverlayNotFound,
    TechnicalOverlayService,
)

_START = date(2023, 1, 2)


def _rows(n: int, *, seed: int = 9, broken_at: int | None = None) -> list[Any]:
    """构造随机游走日线行；broken_at 处最高价缺失。"""
    rng = random.Random(seed)
    close = 4000.0
    rows: list[Any] = []
    for i in range(n):
        close *= math.exp(rng.gauss(0.0003, 0.012))
        rows.append(
            SimpleNamespace(
                trade_date=_START + timedelta(days=i),
                high_price=None if i == broken_at else close * (1 + abs(rng.gauss(0, 0.005))),
                low_price=close * (1 - abs(rng.gauss(0, 0.005))),
                close_price=close,
            )
        )
    return rows


@pytest.fixture()
def fake_bars(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """替换日线仓储，返回可修改的行列表。"""
    rows: list[Any] = _rows(400)

    def _range(self: Any, code: str, start: date, end: date) -> list[Any]:
        return [r for r in rows if start <= r.trade_date <= end]

    def _latest(self: Any, code: str) -> date | None:
        return rows[-1].trade_date if rows else None

    monkeypatch.setattr(IndexDailyBarRepository, "find_by_code_date_range", _range)
    monkeypatch.setattr(IndexDailyBarRepository, "get_latest_date", _latest)
    return rows


class TestTechnicalOverlayService:
    def test_overlay_uses_bars_up_to_end_date(self, fake_bars: list[Any]) -> None:
        """截止日之后的行情不参与计算，as_of 为截止日前最后一根 K 线。"""
        service = TechnicalOverlayService(MagicMock())
        end = fake_bars[330].trade_date
        result = service.overlay("000300", end, OverlayParams())
        assert result.as_of == end
        assert result.close == pytest.approx(fake_bars[330].close_price, rel=1e-6)
        assert all(p.trade_date <= end for p in result.pivots)
        assert set(result.pattern_states) == {
            "pullback_hold",
            "breakout_retest_hold",
            "support_break_reclaim",
            "double_top_confirmed",
            "double_bottom_confirmed",
        }
        for line in (result.up_line, result.down_line):
            if line is not None:
                assert line.start_date <= line.end_date == end
                assert line.touch_count == len(line.touch_dates)

    def test_overlay_matches_after_future_bars_appended(self, fake_bars: list[Any]) -> None:
        """追加未来行情不改变既定截止日的叠加结果。"""
        service = TechnicalOverlayService(MagicMock())
        end = fake_bars[350].trade_date
        before = service.overlay("000300", end, OverlayParams())
        last = fake_bars[-1].trade_date
        for offset, row in enumerate(_rows(60, seed=99), start=1):
            row.trade_date = last + timedelta(days=offset)
            fake_bars.append(row)
        after = service.overlay("000300", end, OverlayParams())
        assert before == after

    def test_rows_missing_high_are_skipped(self, fake_bars: list[Any]) -> None:
        """缺最高价的行被剔除，不以收盘价顶替。"""
        fake_bars[:] = _rows(400, broken_at=399)
        result = TechnicalOverlayService(MagicMock()).overlay("000300", None, OverlayParams())
        assert result.as_of == fake_bars[398].trade_date

    def test_no_bars_raises_not_found(self, fake_bars: list[Any]) -> None:
        """没有任何日线时报 404 语义异常。"""
        fake_bars.clear()
        with pytest.raises(TechnicalOverlayNotFound):
            TechnicalOverlayService(MagicMock()).overlay("000300", None, OverlayParams())

    def test_td_status_matches_domain(self, fake_bars: list[Any]) -> None:
        """TD 状态与领域函数在同一清洗序列上的结果一致。"""
        from quant_etf_api.domain.technical.series import PriceSeries
        from quant_etf_api.domain.technical.td_sequential import td_sequential

        end = fake_bars[350].trade_date
        status = TechnicalOverlayService(MagicMock()).td_status("000300", end)
        assert status["as_of"] == end.isoformat()
        assert status["window"] == 120
        rows = [r for r in fake_bars if r.trade_date <= end]
        series = PriceSeries(
            [r.high_price for r in rows], [r.low_price for r in rows], [r.close_price for r in rows]
        )
        expected = td_sequential(series, len(rows) - 1, 120)
        assert expected is not None
        assert status["setup_count"] == pytest.approx(expected["setup_count"])
        assert status["countdown"] == pytest.approx(expected["countdown"])

    def test_td_status_short_history_has_no_components(self, fake_bars: list[Any]) -> None:
        """回放数据不足时只返回截止日与窗口。"""
        status = TechnicalOverlayService(MagicMock()).td_status("000300", fake_bars[50].trade_date)
        assert set(status) == {"as_of", "window"}
        fake_bars.clear()
        with pytest.raises(TechnicalOverlayNotFound):
            TechnicalOverlayService(MagicMock()).td_status("000300", date(2023, 6, 1))

    def test_invalid_params_raise(self, fake_bars: list[Any]) -> None:
        """窗口容纳不下摆动点时报 422 语义异常。"""
        with pytest.raises(TechnicalOverlayError):
            TechnicalOverlayService(MagicMock()).overlay(
                "000300", None, OverlayParams(trend_window=40, span=20)
            )


@pytest.fixture()
def client() -> Iterator[TestClient]:
    """构造测试客户端并替换数据库会话依赖。"""
    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        yield TestClient(app, raise_server_exceptions=False)
    finally:
        app.dependency_overrides.pop(get_db, None)


class TestTechnicalOverlayApi:
    def test_ok(self, client: TestClient, fake_bars: list[Any]) -> None:
        """正常返回叠加结构。"""
        response = client.get("/api/market-data/indexes/000300/technical-overlay")
        assert response.status_code == 200
        body = response.json()
        assert body["index_code"] == "000300"
        assert body["as_of"] == fake_bars[-1].trade_date.isoformat()
        assert body["params"]["trend_window"] == 120

    def test_not_found(self, client: TestClient, fake_bars: list[Any]) -> None:
        """无日线返回 404。"""
        fake_bars.clear()
        response = client.get("/api/market-data/indexes/000300/technical-overlay")
        assert response.status_code == 404

    @pytest.mark.parametrize(
        "query",
        ["swing_span=1", "trend_window=40&swing_span=20", "break_pct=0"],
    )
    def test_invalid_params(self, client: TestClient, fake_bars: list[Any], query: str) -> None:
        """越界参数与非法组合返回 422。"""
        response = client.get(f"/api/market-data/indexes/000300/technical-overlay?{query}")
        assert response.status_code == 422


class TestGapOverlay:
    def test_gaps_listed_with_fill_dates(self, fake_bars: list[Any]) -> None:
        """区间内的缺口与 domain 识别一致，回补日不晚于截止日。"""
        rows = _rows(60)
        # 第 40 根整体上移 5% 形成向上缺口，第 45 根回到原位回补
        for row in rows[40:45]:
            row.high_price *= 1.05
            row.low_price *= 1.05
            row.close_price *= 1.05
        fake_bars[:] = rows
        service = TechnicalOverlayService(MagicMock())
        result = service.gaps("000300", rows[30].trade_date, None, 1.0)
        gap = next(g for g in result.gaps if g.trade_date == rows[40].trade_date)
        assert gap.direction == 1
        assert gap.lower == pytest.approx(rows[39].high_price, rel=1e-6)
        assert gap.upper == pytest.approx(rows[40].low_price, rel=1e-6)
        assert all(g.trade_date >= rows[30].trade_date for g in result.gaps)
        early = service.gaps("000300", rows[30].trade_date, rows[42].trade_date, 1.0)
        assert next(g for g in early.gaps if g.trade_date == rows[40].trade_date).fill_date is None
        assert early.end_date == rows[42].trade_date

    def test_start_after_end_raises(self, fake_bars: list[Any]) -> None:
        """起始日晚于截止日报 422 语义异常。"""
        with pytest.raises(TechnicalOverlayError):
            TechnicalOverlayService(MagicMock()).gaps(
                "000300", fake_bars[-1].trade_date + timedelta(days=5), None, 0.0
            )

    def test_route_semantics(self, client: TestClient, fake_bars: list[Any]) -> None:
        """路由 200；没有日线时 404。"""
        start = fake_bars[300].trade_date.isoformat()
        resp = client.get(f"/api/market-data/indexes/000300/gap-overlay?start_date={start}")
        assert resp.status_code == 200
        assert resp.json()["index_code"] == "000300"
        fake_bars.clear()
        resp = client.get(f"/api/market-data/indexes/000300/gap-overlay?start_date={start}")
        assert resp.status_code == 404
