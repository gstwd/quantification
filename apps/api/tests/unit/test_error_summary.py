"""错误摘要：运行记录与数据健康快照不得写入 SQL 语句与绑定参数。"""

from __future__ import annotations

from sqlalchemy.exc import OperationalError

from quant_etf_api.domain.common.errors import (
    ERROR_SUMMARY_MAX_LENGTH,
    compact_error_text,
    describe_exception,
)


def _bulk_insert_error(rows: int) -> OperationalError:
    """构造批量写入时连接中断产生的 SQLAlchemy 异常。"""
    statement = "INSERT INTO index_daily_bar (trade_date, index_code) VALUES " + ", ".join(
        f"(%(trade_date_m{i})s::DATE, %(index_code_m{i})s::VARCHAR)" for i in range(rows)
    )
    params = {f"index_code_m{i}": "H30269" for i in range(rows)}
    orig = Exception("consuming input failed: SSL error: unexpected eof while reading")
    return OperationalError(statement, params, orig)


def test_describe_exception_drops_sql_and_parameters() -> None:
    """批量写入失败只保留异常类型与驱动层原因。"""
    exc = _bulk_insert_error(5000)
    assert len(str(exc)) > 100_000

    summary = describe_exception(exc)

    assert summary == (
        "OperationalError: (builtins.Exception) consuming input failed: "
        "SSL error: unexpected eof while reading"
    )


def test_compact_error_text_truncates_with_original_length() -> None:
    """普通超长错误截断到上限，并注明原长度。"""
    text = "RuntimeError: " + "x" * 2000

    summary = compact_error_text(text)

    assert len(summary) == ERROR_SUMMARY_MAX_LENGTH
    assert summary.startswith("RuntimeError: xxx")
    assert summary.endswith(f"（已截断，原长 {len(text)} 字符）")


def test_compact_error_text_collapses_whitespace() -> None:
    """多行驱动错误合并为单行，短文本保持原意。"""
    assert compact_error_text("ValueError: bad\n  DETAIL:  row 3\n") == (
        "ValueError: bad DETAIL: row 3"
    )


def test_compact_error_text_strips_joined_sql_segments() -> None:
    """已含 SQL 段的历史错误文本同样能被压缩。"""
    text = (
        "OperationalError: (psycopg.OperationalError) SSL error\n"
        "[SQL: INSERT INTO t VALUES (%(a)s)]\n[parameters: {'a': 1}]\n"
        "(Background on this error at: https://sqlalche.me/e/20/e3q8)"
    )

    assert compact_error_text(text) == "OperationalError: (psycopg.OperationalError) SSL error"
