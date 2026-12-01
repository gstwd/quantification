"""因子说明书的数据结构。

说明书是面向用户的结构化文档，跟随模板代码维护、不落库：因子中心详情页通过
``GET /factors/`` 的 ``guide`` 字段读取。正文只描述当前计算口径与读图方法，
不构成投资建议。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ParameterGuide:
    """单个可调参数的说明。

    Attributes:
        meaning: 参数含义（控制计算中的哪一部分）。
        tuning: 调整依据：调大 / 调小的效果、常用取值与选择理由。
    """

    meaning: str
    tuning: str


@dataclass(frozen=True)
class FactorGuide:
    """因子模板说明书。

    Attributes:
        summary: 一句话定义：衡量什么。
        formula: 本系统的计算口径（含实现细节与单位）。
        usage: 用法要点：在择时 / 打分 / 过滤 / 排序中的典型用法与阈值。
        parameters: 参数名 → 参数说明，键集合与模板 parameter_schema 一致。
        chart_reading: 因子详情页时间序列图形的解读要点。
        scenarios: 适用场景。
        drawbacks: 弊端与使用陷阱。
    """

    summary: str
    formula: str
    usage: tuple[str, ...]
    chart_reading: tuple[str, ...]
    scenarios: tuple[str, ...]
    drawbacks: tuple[str, ...]
    parameters: Mapping[str, ParameterGuide] = field(default_factory=dict)

    def to_payload(self) -> dict[str, Any]:
        """转换为 API 响应载荷。

        Returns:
            可直接序列化为 JSON 的字典。
        """
        return {
            "summary": self.summary,
            "formula": self.formula,
            "usage": list(self.usage),
            "parameters": {
                key: {"meaning": spec.meaning, "tuning": spec.tuning}
                for key, spec in self.parameters.items()
            },
            "chart_reading": list(self.chart_reading),
            "scenarios": list(self.scenarios),
            "drawbacks": list(self.drawbacks),
        }


# 常用参数说明片段：窗口类参数的通用调整依据
WINDOW_TUNING = (
    "窗口越长越平滑、对噪声越不敏感，但滞后越大；越短越灵敏、假信号越多。"
    "常用取值：5≈一周、20≈一个月、60≈一个季度、120≈半年、250≈一年。"
)
