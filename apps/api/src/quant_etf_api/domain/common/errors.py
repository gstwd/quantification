"""运行记录与数据健康快照中的错误摘要。

错误信息会写入 ``research_run``、``research_run_item``、``background_job`` 与
``data_health_snapshot.issue_summary``，并原样展示在运行记录与数据管理页面。
SQLAlchemy 语句异常的 ``str()`` 会附带完整 SQL 与全部绑定参数，批量写入失败
时可达数 MB；这里只保留异常类型与驱动层原因，并限制摘要长度。
"""

from __future__ import annotations

import re

# 单条错误摘要的最大字符数，足够容纳驱动层原因与关键上下文。
ERROR_SUMMARY_MAX_LENGTH = 500

# SQLAlchemy 异常文本中从 SQL 语句开始的附加段（SQL、参数与文档链接）。
_SQLALCHEMY_DETAIL = re.compile(r"\s*\[SQL: .*\Z", re.DOTALL)
_SQLALCHEMY_BACKGROUND = re.compile(r"\s*\(Background on this error at: [^)]*\)")
_WHITESPACE = re.compile(r"\s+")


def compact_error_text(text: str, max_length: int = ERROR_SUMMARY_MAX_LENGTH) -> str:
    """把错误文本压缩为适合落库展示的单行摘要。

    去掉 SQLAlchemy 附带的 SQL 语句、绑定参数与文档链接，合并空白，
    超长时截断并注明原长度。

    Args:
        text: 原始错误文本。
        max_length: 摘要最大字符数。

    Returns:
        压缩后的错误摘要。
    """
    stripped = _SQLALCHEMY_DETAIL.sub("", text)
    stripped = _SQLALCHEMY_BACKGROUND.sub("", stripped)
    compact = _WHITESPACE.sub(" ", stripped).strip()
    if len(compact) <= max_length:
        return compact
    suffix = f"…（已截断，原长 {len(compact)} 字符）"
    return compact[: max(0, max_length - len(suffix))] + suffix


def describe_exception(exc: BaseException, max_length: int = ERROR_SUMMARY_MAX_LENGTH) -> str:
    """生成 ``异常类型: 原因`` 形式的错误摘要。

    Args:
        exc: 捕获到的异常。
        max_length: 摘要最大字符数。

    Returns:
        不含 SQL 语句与绑定参数的错误摘要。
    """
    return compact_error_text(f"{type(exc).__name__}: {exc}", max_length)
