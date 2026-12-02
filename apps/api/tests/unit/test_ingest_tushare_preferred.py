"""测试摄取服务层的 Tushare 优先编排（估值/宏观/成分降级逻辑）。"""

from __future__ import annotations

from datetime import date
from unittest.mock import MagicMock

import pytest

from quant_etf_api.infra.clients.akshare_index import IndexValuation
from quant_etf_api.infra.clients.akshare_macro import MacroIndicator
from quant_etf_api.services.ingest_service import IngestService


class _FakeUsMacroClient:
    """假美国宏观客户端（不发网络请求）。"""

    def __init__(self, rows: list[MacroIndicator] | None = None) -> None:
        self._rows = rows or []

    def fetch_us_macro(self) -> list[MacroIndicator]:
        """返回预置的美国宏观记录。"""
        return self._rows


@pytest.fixture(autouse=True)
def _no_us_network(monkeypatch) -> None:
    """宏观编排测试中美国宏观客户端一律替换为空的假客户端。"""
    monkeypatch.setattr(
        "quant_etf_api.services.ingest_service.UsMacroClient", lambda: _FakeUsMacroClient()
    )


def _service() -> IngestService:
    """构造测试用 IngestService（DB 为 MagicMock）。"""
    db = MagicMock()
    return IngestService(db)


def _valuation(code: str, pe: float = 10.0) -> list[IndexValuation]:
    """构造单日估值样本。"""
    return [
        IndexValuation(
            trade_date=date(2026, 9, 8),
            pe=pe,
            pe_percentile=50.0,
            pb=1.0,
            pb_percentile=50.0,
            dividend_yield=None,
            source=code,
        )
    ]


class _FakeTushareValuation:
    """可配置的假 Tushare 估值客户端。"""

    def __init__(
        self,
        values: list[IndexValuation] | None = None,
        error: Exception | None = None,
        supported: bool = True,
    ) -> None:
        self.values = values
        self.error = error
        self.supported = supported

    def is_configured(self) -> bool:
        """模拟已配置 Token。"""
        return True

    def supports(self, index_code: str) -> bool:
        """按构造参数返回覆盖范围。"""
        return self.supported

    def fetch_index_valuation(self, index_code: str) -> list[IndexValuation]:
        """按预设返回数据或抛错。"""
        if self.error is not None:
            raise self.error
        return self.values or []


class _FakeAkShareValuation:
    """假 AkShare 估值客户端。"""

    def __init__(
        self, values: list[IndexValuation] | None = None, error: Exception | None = None
    ) -> None:
        self.values = values
        self.error = error

    def fetch_index_valuation(self, index_code: str) -> list[IndexValuation]:
        """返回预设数据或抛错。"""
        if self.error is not None:
            raise self.error
        return self.values or []


class TestValuationPreferred:
    """指数估值以中证官网（AkShare）为主、Tushare 兜底的编排。"""

    def _patch(self, monkeypatch, *, tushare: _FakeTushareValuation, akshare: _FakeAkShareValuation) -> None:
        """替换两个估值客户端。"""
        monkeypatch.setattr(
            "quant_etf_api.services.ingest_service.TushareIndexValuationClient", lambda: tushare
        )
        monkeypatch.setattr(
            "quant_etf_api.services.ingest_service.AkShareIndexClient", lambda: akshare
        )

    def test_akshare_preferred_even_when_tushare_available(self, monkeypatch) -> None:
        """AkShare 成功时采用中证官网，即使 Tushare 覆盖该指数（避免按天混用口径）。"""
        self._patch(
            monkeypatch,
            tushare=_FakeTushareValuation(values=_valuation("tushare")),
            akshare=_FakeAkShareValuation(values=_valuation("csindex")),
        )
        result = _service()._fetch_index_valuation_preferred("000300")
        assert result[0].source == "csindex"

    def test_akshare_empty_falls_back_to_tushare(self, monkeypatch) -> None:
        """AkShare 返回空时由 Tushare 兜底，并记录降级。"""
        self._patch(
            monkeypatch,
            tushare=_FakeTushareValuation(values=_valuation("tushare")),
            akshare=_FakeAkShareValuation(values=[]),
        )
        svc = _service()
        result = svc._fetch_index_valuation_preferred("000300")
        assert result[0].source == "tushare"
        assert svc._last_fallbacks[0]["from"] == "akshare"
        assert svc._last_fallbacks[0]["to"] == "tushare"

    def test_akshare_error_falls_back_to_tushare(self, monkeypatch) -> None:
        """AkShare 抛错时由 Tushare 兜底。"""
        self._patch(
            monkeypatch,
            tushare=_FakeTushareValuation(values=_valuation("tushare")),
            akshare=_FakeAkShareValuation(error=RuntimeError("csindex down")),
        )
        result = _service()._fetch_index_valuation_preferred("000300")
        assert result[0].source == "tushare"

    def test_akshare_error_without_fallback_raises(self, monkeypatch) -> None:
        """Tushare 不覆盖该指数时，AkShare 的错误原样抛出，由调用方记为分区失败。"""
        import pytest

        self._patch(
            monkeypatch,
            tushare=_FakeTushareValuation(values=_valuation("tushare"), supported=False),
            akshare=_FakeAkShareValuation(error=RuntimeError("csindex down")),
        )
        with pytest.raises(RuntimeError, match="csindex down"):
            _service()._fetch_index_valuation_preferred("000852")

    def test_primary_source_replaces_tushare_fallback_rows(self, monkeypatch) -> None:
        """主来源恢复后写入时只覆盖 Tushare 兜底写入的行。"""
        svc = _service()
        monkeypatch.setattr(
            svc, "_fetch_index_valuation_preferred", lambda _code: _valuation("csindex")
        )
        insert = MagicMock(return_value=1)
        monkeypatch.setattr(svc, "_insert_index_valuations", insert)

        assert svc._fetch_and_upsert_index_valuation("000300") == 1
        assert insert.call_args.kwargs == {"replace_sources": {"tushare"}}

    def test_fallback_rows_do_not_replace_existing(self, monkeypatch) -> None:
        """Tushare 兜底数据只补新日期，不覆盖已有主来源行。"""
        svc = _service()
        monkeypatch.setattr(
            svc, "_fetch_index_valuation_preferred", lambda _code: _valuation("tushare")
        )
        insert = MagicMock(return_value=1)
        monkeypatch.setattr(svc, "_insert_index_valuations", insert)

        svc._fetch_and_upsert_index_valuation("000300")
        assert insert.call_args.kwargs == {}

    def test_replace_sources_compiles_to_conditional_upsert(self) -> None:
        """replace_sources 生成带 WHERE 的 ON CONFLICT DO UPDATE，并按 rowcount 计数。"""
        from sqlalchemy.dialects import postgresql

        db = MagicMock()
        db.execute.return_value = MagicMock(rowcount=1)
        svc = IngestService(db)

        assert (
            svc._insert_index_valuations(
                "000300", _valuation("csindex"), replace_sources={"tushare"}
            )
            == 1
        )
        sql = str(db.execute.call_args.args[0].compile(dialect=postgresql.dialect()))
        assert "ON CONFLICT ON CONSTRAINT uq_index_valuation DO UPDATE" in sql
        assert "WHERE index_valuation.source IN" in sql


class _FakeMacroClient:
    """按组返回可配置的假宏观客户端。"""

    def __init__(
        self,
        cpi: list[MacroIndicator] | None = None,
        pmi: list[MacroIndicator] | None = None,
        lpr: list[MacroIndicator] | None = None,
        cpi_error: Exception | None = None,
        pmi_error: Exception | None = None,
        lpr_error: Exception | None = None,
        configured: bool = True,
    ) -> None:
        self._data = {"CPI": cpi, "PMI": pmi, "LPR": lpr}
        self._errors = {"CPI": cpi_error, "PMI": pmi_error, "LPR": lpr_error}
        self.configured = configured

    def is_configured(self) -> bool:
        """返回是否配置。"""
        return self.configured

    def _fetch(self, key: str) -> list[MacroIndicator]:
        """按组返回或抛错。"""
        if self._errors.get(key) is not None:
            raise self._errors[key]
        return self._data.get(key) or []

    def fetch_cpi_monthly(self) -> list[MacroIndicator]:
        """返回 CPI 组。"""
        return self._fetch("CPI")

    def fetch_money_supply(self) -> list[MacroIndicator]:
        """返回货币供应组（缺省为空）。"""
        return self._fetch("M")

    def fetch_social_financing(self) -> list[MacroIndicator]:
        """返回社融组（缺省为空）。"""
        return self._fetch("SF")

    def fetch_pmi(self) -> list[MacroIndicator]:
        """返回 PMI 组。"""
        return self._fetch("PMI")

    def fetch_lpr(self) -> list[MacroIndicator]:
        """返回 LPR 组。"""
        return self._fetch("LPR")

    def fetch_ppi(self) -> list[MacroIndicator]:
        """返回 PPI 组（缺省为空）。"""
        return self._fetch("PPI")

    def fetch_gdp(self) -> list[MacroIndicator]:
        """返回 GDP 组（缺省为空）。"""
        return self._fetch("GDP")

    def fetch_new_loans(self) -> list[MacroIndicator]:
        """返回新增贷款组（缺省为空）。"""
        return self._fetch("LOANS")

    def fetch_industrial_production(self) -> list[MacroIndicator]:
        """返回工业增加值组（缺省为空）。"""
        return self._fetch("IP")

    def fetch_retail_sales(self) -> list[MacroIndicator]:
        """返回社零组（缺省为空）。"""
        return self._fetch("RETAIL")

    def fetch_exports(self) -> list[MacroIndicator]:
        """返回出口组（缺省为空）。"""
        return self._fetch("EXPORTS")


def _macro(code: str, source: str) -> MacroIndicator:
    """构造宏观指标样本。"""
    return MacroIndicator(
        indicator_code=code,
        indicator_name=code,
        period="2026-08",
        value=1.0,
        unit="%",
        period_date="2026-08-01",
        source=source,
    )


class TestMacroPreferred:
    """宏观指标按组 Tushare 优先编排。"""

    def test_group_independent_fallback(self, monkeypatch) -> None:
        """LPR 组失败不影响 CPI/PMI 组。"""
        ts_client = _FakeMacroClient(
            cpi=[_macro("cpi", "tushare")],
            pmi=[_macro("pmi", "tushare")],
            lpr_error=RuntimeError("频次超限"),
        )
        ak_client = _FakeMacroClient(
            cpi=[_macro("cpi", "akshare")],
            pmi=[_macro("pmi", "akshare")],
            lpr=[_macro("lpr1y", "akshare")],
            configured=False,
        )
        monkeypatch.setattr(
            "quant_etf_api.services.ingest_service.TushareMacroClient",
            lambda: ts_client,
        )
        monkeypatch.setattr(
            "quant_etf_api.services.ingest_service.AkShareMacroClient",
            lambda: ak_client,
        )
        rows = _service()._fetch_macro_indicators_preferred()
        sources = {(row.indicator_code, row.source) for row in rows}
        assert ("cpi", "tushare") in sources
        assert ("pmi", "tushare") in sources
        assert ("lpr1y", "akshare") in sources

    def test_cpi_never_falls_back_to_akshare(self, monkeypatch) -> None:
        """Tushare CPI 失败或为空时不回退 AkShare，CPI 组本次无数据、不记降级。"""
        ts_client = _FakeMacroClient(cpi_error=RuntimeError("频次超限"))
        ak_client = _FakeMacroClient(cpi=[_macro("cpi", "akshare")], configured=False)
        monkeypatch.setattr(
            "quant_etf_api.services.ingest_service.TushareMacroClient", lambda: ts_client
        )
        monkeypatch.setattr(
            "quant_etf_api.services.ingest_service.AkShareMacroClient", lambda: ak_client
        )
        service = _service()
        rows = service._fetch_macro_indicators_preferred()
        assert not any(row.indicator_code == "cpi" for row in rows)
        assert "cpi" not in {item["partition_key"] for item in service._last_fallbacks}

    def test_tushare_empty_falls_back(self, monkeypatch) -> None:
        """Tushare 某组返回空时该组回退 AkShare。"""
        monkeypatch.setattr(
            "quant_etf_api.services.ingest_service.TushareMacroClient",
            lambda: _FakeMacroClient(pmi=[]),
        )
        ak_client = _FakeMacroClient(
            pmi=[_macro("pmi", "akshare")],
            configured=False,
        )
        monkeypatch.setattr(
            "quant_etf_api.services.ingest_service.AkShareMacroClient",
            lambda: ak_client,
        )
        rows = _service()._fetch_macro_indicators_preferred()
        assert any(row.indicator_code == "pmi" and row.source == "akshare" for row in rows)

    def test_single_source_groups_skip_tushare(self, monkeypatch) -> None:
        """只有 AkShare / FRED 来源的组直接调用唯一来源，不记为降级。"""
        ts_client = _FakeMacroClient(cpi=[_macro("cpi", "tushare")])
        ak_client = _FakeMacroClient(configured=False)
        ak_client._data["LOANS"] = [_macro("new_loans", "akshare")]
        ak_client._data["EXPORTS"] = [_macro("exports_yoy", "akshare")]
        us_rows = [_macro("us_nfp", "fred")]
        monkeypatch.setattr(
            "quant_etf_api.services.ingest_service.TushareMacroClient", lambda: ts_client
        )
        monkeypatch.setattr(
            "quant_etf_api.services.ingest_service.AkShareMacroClient", lambda: ak_client
        )
        monkeypatch.setattr(
            "quant_etf_api.services.ingest_service.UsMacroClient",
            lambda: _FakeUsMacroClient(us_rows),
        )
        service = _service()
        rows = service._fetch_macro_indicators_preferred()
        sources = {(row.indicator_code, row.source) for row in rows}
        assert {("new_loans", "akshare"), ("exports_yoy", "akshare"), ("us_nfp", "fred")} <= sources
        fallback_keys = {item["partition_key"] for item in service._last_fallbacks}
        assert not fallback_keys & {"loans", "exports", "us"}
