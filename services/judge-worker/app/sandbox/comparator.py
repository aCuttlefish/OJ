"""输出比对与失败用例裁剪。

契约（docs/06 详细设计 2.4）：
- 逐行 ``rstrip()`` 去尾部空白后比对（同时忽略末尾空行）；
- 失败用例 ``case_index`` 为 1-based，``input`` / ``expected`` / ``actual`` 超长截断至 500 字符；
- 编译/运行报错信息截断至 1KB（按字节）。
"""

from __future__ import annotations

FAILED_FIELD_LIMIT = 500


def truncate_chars(text: str, limit: int = FAILED_FIELD_LIMIT) -> str:
    """按字符数截断（失败用例字段要求 500 字符）。"""
    if text is None:
        return ""
    return text[:limit] if len(text) > limit else text


def truncate_bytes(text: str, limit: int) -> str:
    """按 UTF-8 字节数截断（错误输出要求 1KB），不破坏多字节字符。"""
    if text is None:
        return ""
    data = text.encode("utf-8", "replace")
    if len(data) <= limit:
        return text
    return data[:limit].decode("utf-8", "ignore")


def _normalize_lines(text: str) -> list[str]:
    if text is None:
        text = ""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    return [line.rstrip() for line in normalized.split("\n")]


def outputs_match(actual: str, expected: str) -> bool:
    """逐行去尾部空白比对；忽略末尾的空白行差异。"""
    actual_lines = _normalize_lines(actual)
    expected_lines = _normalize_lines(expected)
    while actual_lines and actual_lines[-1] == "":
        actual_lines.pop()
    while expected_lines and expected_lines[-1] == "":
        expected_lines.pop()
    return actual_lines == expected_lines


def build_failed_case(
    case_index: int,
    input_text: str,
    expected: str,
    actual: str,
) -> dict:
    return {
        "case_index": int(case_index),
        "input": truncate_chars(input_text or "", FAILED_FIELD_LIMIT),
        "expected": truncate_chars(expected or "", FAILED_FIELD_LIMIT),
        "actual": truncate_chars(actual or "", FAILED_FIELD_LIMIT),
    }
