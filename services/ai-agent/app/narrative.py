"""诊断文本生成：Mock 模式结论、LLM 不可用时的规则降级摘要、边界用例挑选。

这里的所有文案都是**确定性**的（不依赖外部大模型），保证 ``LLM_MOCK_MODE=true`` 与
「LLM 超时降级」两条路径在断网环境下也能输出稳定、确定性的中文诊断。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

STATUS_LABELS = {
    "AC": "通过",
    "WA": "答案错误",
    "TLE": "超时",
    "MLE": "内存超限",
    "RE": "运行时错误",
    "CE": "编译错误",
    "SE": "系统内部错误",
    "PENDING": "等待判题",
    "JUDGING": "判题中",
}

_STATUS_ADVICE = {
    "WA": "常见原因是边界条件（0、负数、极大值）、分支条件写反、输出格式（换行/空格）不符合要求，或数值运算溢出。",
    "TLE": "常见原因是算法时间复杂度过高、循环边界写错导致多算、或存在死循环 / 未及时退出的读入循环。",
    "MLE": "常见原因是数组或数据结构开辟过大、递归过深占用栈空间，或存在不必要的内存拷贝导致超出题目内存限制。",
    "RE": "常见原因是数组下标越界、除以 0、递归过深导致栈溢出、或未对空输入做判空保护。",
    "CE": "请根据编译器输出逐条修正语法或类型错误，编译不通过时判题结果固定为 CE。",
    "AC": "本次提交已通过全部测试用例，不需要修改代码。",
    "SE": "评测机内部异常，与代码逻辑无关，建议稍后重新提交一次。",
    "PENDING": "提交还在排队，判题结果尚未产生。",
    "JUDGING": "判题正在进行中，稍等片刻后再查看结果。",
}


@dataclass(frozen=True)
class BoundaryCase:
    """AI 用来向沙箱验证的边界测试用例。"""

    stdin: str
    expected_output: str | None
    source: str  # failed_case | sample | empty


def status_label(status: str) -> str:
    return STATUS_LABELS.get(status, status or "UNKNOWN")


def _text(value) -> str:
    if value is None:
        return ""
    return str(value)


def clip(value, limit: int) -> str:
    text = _text(value)
    if len(text) <= limit:
        return text
    return text[:limit] + f"…（已截断 {len(text) - limit} 字符）"


def pick_boundary_case(detail: dict) -> BoundaryCase:
    """确定向沙箱验证用的边界用例。

    优先级：首个失败用例（能真实复现错误）> 题目样例 > 空输入。
    """
    failed = detail.get("failed_case")
    if isinstance(failed, dict) and _text(failed.get("input")):
        expected = _text(failed.get("expected"))
        return BoundaryCase(
            stdin=_text(failed.get("input")),
            expected_output=expected or None,
            source="failed_case",
        )
    samples = detail.get("samples")
    if isinstance(samples, list) and samples and isinstance(samples[0], dict):
        sample = samples[0]
        expected = _text(sample.get("output"))
        return BoundaryCase(
            stdin=_text(sample.get("input")),
            expected_output=expected or None,
            source="sample",
        )
    return BoundaryCase(stdin="", expected_output=None, source="empty")


def _failed_case_line(detail: dict) -> str:
    failed = detail.get("failed_case")
    if not isinstance(failed, dict):
        return "- 本次提交没有失败用例（或尚未产生失败用例）。"
    return (
        f"- 首个失败用例（第 {failed.get('case_index')} 个）："
        f"输入 `{clip(failed.get('input'), 300)}`，"
        f"期望 `{clip(failed.get('expected'), 300)}`，"
        f"实际 `{clip(failed.get('actual'), 300)}`。"
    )


def build_rule_based_analysis(detail: dict) -> str:
    """基于 ``failed_case`` 与 ``error_output`` 拼装的规则化错因摘要。

    用于两处：① LLM 超时/限流降级（50302）；② 达到最大工具调用轮次后的兜底结论。
    """
    status = _text(detail.get("status")) or "UNKNOWN"
    title = _text(detail.get("problem_title")) or f"题目 {detail.get('problem_id')}"
    language = _text(detail.get("language")) or "unknown"
    passed = detail.get("passed_cases")
    total = detail.get("total_cases")
    time_ms = detail.get("time_ms")
    time_limit = detail.get("time_limit_ms")

    lines = [
        "【基础错因分析（规则生成，未使用大模型）】",
        f"- 提交 #{detail.get('id')}，题目《{title}》，语言 {language}，判题状态 {status}（{status_label(status)}）。",
        f"- 通过用例 {passed}/{total}，耗时 {time_ms}ms，题目时限 {time_limit}ms。",
        _failed_case_line(detail),
    ]

    error_output = _text(detail.get("error_output")).strip()
    if error_output:
        lines.append(f"- 程序输出/错误信息：`{clip(error_output, 300)}`。")

    advice = _STATUS_ADVICE.get(status, "请结合题目描述与失败用例逐项核对代码逻辑。")
    lines.append(f"- 初步判断：{advice}")
    lines.append(
        "- 说明：云端大模型当前不可用，以上为规则化兜底结论；恢复后重试可获得完整的自动诊断与沙箱验证。"
    )
    return "\n".join(lines)


def build_mock_analysis(
    detail: dict,
    dry_result: dict | None,
    boundary: BoundaryCase,
    *,
    mode: str = "fix",
) -> str:
    """Mock 模式下的完整诊断文本（结构化、确定性，便于离线测试复现）。"""
    status = _text(detail.get("status")) or "UNKNOWN"
    title = _text(detail.get("problem_title")) or f"题目 {detail.get('problem_id')}"
    language = _text(detail.get("language")) or "unknown"
    time_ms = detail.get("time_ms")
    time_limit = detail.get("time_limit_ms")
    memory_limit = detail.get("memory_limit_mb")

    lines = [
        "【AI 诊断结论（Mock 模式：不调用外部大模型，但仍会真实调用判题沙箱）】",
        "",
        "一、提交概况",
        f"- 提交 #{detail.get('id')}｜题目《{title}》｜语言 {language}｜状态 {status}（{status_label(status)}）",
        f"- 通过用例 {detail.get('passed_cases')}/{detail.get('total_cases')}，耗时 {time_ms}ms，内存 {detail.get('memory_kb')}KB",
        f"- 题目限制：时间 {time_limit}ms，内存 {memory_limit}MB",
        "",
        "二、错因定位",
        _failed_case_line(detail),
        f"- 判断：{_STATUS_ADVICE.get(status, '请结合题目描述与失败用例逐项核对代码逻辑。')}",
    ]

    error_output = _text(detail.get("error_output")).strip()
    if error_output:
        lines.append(f"- 程序输出/错误信息：`{clip(error_output, 300)}`")

    lines += ["", "三、沙箱验证（run_dry_judge 真实执行）"]
    if boundary.source == "failed_case":
        lines.append(f"- 边界用例来源：首个失败用例（输入 `{clip(boundary.stdin, 300)}`），用于复现原始错误。")
    elif boundary.source == "sample":
        lines.append(f"- 边界用例来源：题目样例（输入 `{clip(boundary.stdin, 300)}`）。")
    else:
        lines.append("- 边界用例来源：空输入（该提交没有可用的失败用例或样例）。")

    if dry_result:
        lines.append(
            f"- 沙箱返回：status={dry_result.get('status')}，耗时 {dry_result.get('time_ms')}ms，"
            f"内存 {dry_result.get('memory_kb')}KB。"
        )
        stdout = _text(dry_result.get("stdout")).strip()
        stderr = _text(dry_result.get("stderr")).strip()
        if stdout:
            lines.append(f"- 沙箱标准输出：`{clip(stdout, 200)}`")
        if stderr:
            lines.append(f"- 沙箱标准错误：`{clip(stderr, 200)}`")
        if dry_result.get("status") == status:
            lines.append("- 结论：沙箱复现了与提交一致的判题状态，说明该边界用例可以作为回归验证用例。")
        else:
            lines.append("- 结论：沙箱结果与提交状态不一致，说明该输入尚未复现原始问题，建议换用更极端的边界数据再试。")
    else:
        lines.append("- 沙箱未返回有效结果，可能是判题服务暂时不可用。")

    if mode == "hint":
        lines += [
            "",
            "四、启发提示",
            "- 观察上面失败用例的输入、期望输出与实际输出，差异出现在哪一步？",
            f"- 结合状态 {status}（{status_label(status)}）：{_STATUS_ADVICE.get(status, '请逐项核对代码逻辑。')}",
            "- 试着自己构造一组最小反例，手动走一遍循环或条件分支再修改提交。",
            "- 当前为启发提示（Mock 模式），不直接给出完整修复代码。",
        ]
    else:
        lines += [
            "",
            "四、修复建议",
            f"- 针对 {status}（{status_label(status)}）：{_STATUS_ADVICE.get(status, '请逐项核对代码逻辑。')}",
            "- 修复后用同一组边界输入重新提交，确认判题状态从失败变为 AC。",
            "- 当前为 Mock 模式，未生成具体修复代码；设置 LLM_MOCK_MODE=false 并配置真实模型后可获得修复代码。",
        ]
    return "\n".join(lines)


def chunk_text(text: str, size: int = 24) -> list[str]:
    """把长文本切成小块，逐块作为 SSE ``token`` 事件推送。"""
    if not text:
        return []
    return [text[i : i + size] for i in range(0, len(text), size)]


_FENCED_CODE_RE = re.compile(r"```[a-zA-Z0-9_+\-]*\s*\n(.*?)```", re.DOTALL)


def extract_suggested_code(text: str) -> str:
    """从模型最终回答中提取最后一个 fenced code block 作为 ``suggested_code``。"""
    blocks = _FENCED_CODE_RE.findall(text or "")
    if not blocks:
        return ""
    return blocks[-1].strip("\n")
