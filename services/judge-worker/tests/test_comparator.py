"""输出比对与截断工具单元测试（不依赖沙箱子进程）。"""

from __future__ import annotations

from app.sandbox.comparator import (
    build_failed_case,
    outputs_match,
    truncate_bytes,
    truncate_chars,
)


def test_outputs_match_ignores_trailing_whitespace_and_trailing_blank_lines():
    assert outputs_match("3\n", "3\n")
    assert outputs_match("3", "3\n")
    assert outputs_match("3   \n\n", "3\n")
    assert outputs_match("a  \r\nb\t\r\n", "a\nb")
    assert outputs_match("", "")
    assert outputs_match("\n\n", "")


def test_outputs_match_keeps_internal_differences():
    assert not outputs_match("3\n", "4\n")
    assert not outputs_match("3 4\n", "34\n")
    assert not outputs_match("\n3\n", "3\n")
    assert not outputs_match("3\n4\n", "3\n")


def test_truncate_chars_and_bytes():
    assert truncate_chars("abcdef", 3) == "abc"
    assert truncate_chars("abc", 3) == "abc"
    text = "中" * 500
    assert len(truncate_bytes(text, 100)) <= 100
    assert truncate_bytes(text, 100).encode("utf-8").__len__() <= 100
    assert truncate_bytes("abc", 10) == "abc"


def test_build_failed_case_truncates_each_field_to_500_chars():
    failed = build_failed_case(3, "i" * 600, "e" * 600, "a" * 600)
    assert failed["case_index"] == 3
    assert len(failed["input"]) == 500
    assert len(failed["expected"]) == 500
    assert len(failed["actual"]) == 500
