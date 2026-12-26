"""工具集单元测试：IDOR 锁、沙箱参数规则、非法入参保护。"""

from __future__ import annotations

from conftest import DETAIL_TLE, DRY_RUN_AC_RESULT, DownstreamStub, make_settings, run

from app.clients import JudgeClient
from app.resolver import ServiceResolver
from app.tools import (
    TOOL_GET_SUBMISSION_CONTEXT,
    TOOL_RUN_DRY_JUDGE,
    TOOL_SCHEMAS,
    ToolExecutor,
)


def _execute(stub: DownstreamStub, name: str, args: dict, detail: dict | None = None):
    settings = make_settings()
    resolver = ServiceResolver(settings)
    judge = JudgeClient(settings, resolver, transport=stub.judge_transport())
    executor = ToolExecutor(settings, detail or DETAIL_TLE, judge, "rid-tool")

    async def scenario():
        try:
            return await executor.execute(name, args)
        finally:
            await judge.close()

    return run(scenario())


def test_tool_schemas_expose_two_frozen_tools():
    names = {schema["function"]["name"] for schema in TOOL_SCHEMAS}
    assert names == {TOOL_GET_SUBMISSION_CONTEXT, TOOL_RUN_DRY_JUDGE}
    dry_schema = [s for s in TOOL_SCHEMAS if s["function"]["name"] == TOOL_RUN_DRY_JUDGE][0]
    assert dry_schema["function"]["parameters"]["properties"]["language"]["enum"] == [
        "python",
        "cpp",
    ]


def test_get_submission_context_reuses_prefetched_context():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_AC_RESULT)
    outcome = _execute(
        stub, TOOL_GET_SUBMISSION_CONTEXT, {"submission_id": 1001}, DETAIL_TLE
    )
    assert outcome.ok is True
    assert outcome.result["submission_id"] == 1001
    assert outcome.result["status"] == "TLE"
    assert outcome.result["time_limit_ms"] == 1000
    assert outcome.result["failed_case"]["case_index"] == 6
    assert "TLE" in outcome.summary
    assert outcome.result["code"].startswith("<untrusted_student_code>\n")
    assert outcome.result["code"].endswith("\n</untrusted_student_code>")
    assert "security_note" in outcome.result
    # 工具内直接复用前置上下文，没有再次请求 problem-submission
    assert stub.problem_requests == []


def test_get_submission_context_rejects_other_submission_id():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_AC_RESULT)
    outcome = _execute(stub, TOOL_GET_SUBMISSION_CONTEXT, {"submission_id": 999})
    assert outcome.ok is False
    assert "error" in outcome.result
    assert "不一致" in outcome.summary
    assert outcome.trace_item()["status"] == "error"


def test_get_submission_context_rejects_invalid_argument():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_AC_RESULT)
    outcome = _execute(stub, TOOL_GET_SUBMISSION_CONTEXT, {"submission_id": "abc"})
    assert outcome.ok is False


def test_unknown_tool_is_reported_not_raised():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_AC_RESULT)
    outcome = _execute(stub, "delete_everything", {})
    assert outcome.ok is False
    assert "未知工具" in outcome.summary


def test_run_dry_judge_passes_expected_output_when_present():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_AC_RESULT)
    outcome = _execute(
        stub,
        TOOL_RUN_DRY_JUDGE,
        {
            "language": "python",
            "code": "print(17984)",
            "stdin": "200000\n",
            "expected_output": "17984\n",
            "time_limit_ms": 1200,
            "memory_limit_mb": 128,
        },
    )
    assert outcome.ok is True
    assert outcome.result["status"] == "AC"
    payload = stub.judge_requests[0]["json"]
    assert payload["expected_output"] == "17984\n"
    assert payload["time_limit_ms"] == 1200
    assert payload["memory_limit_mb"] == 128


def test_run_dry_judge_omits_expected_output_when_empty():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_AC_RESULT)
    _execute(
        stub,
        TOOL_RUN_DRY_JUDGE,
        {"language": "python", "code": "print(1)", "stdin": "", "expected_output": ""},
    )
    payload = stub.judge_requests[0]["json"]
    assert "expected_output" not in payload, "空字符串不能被当成期望输出传下去"


def test_run_dry_judge_omits_expected_output_when_absent():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_AC_RESULT)
    _execute(stub, TOOL_RUN_DRY_JUDGE, {"language": "python", "code": "print(1)", "stdin": ""})
    payload = stub.judge_requests[0]["json"]
    assert "expected_output" not in payload


def test_run_dry_judge_defaults_to_problem_limits():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_AC_RESULT)
    _execute(stub, TOOL_RUN_DRY_JUDGE, {"language": "python", "code": "print(1)", "stdin": ""})
    payload = stub.judge_requests[0]["json"]
    assert payload["time_limit_ms"] == DETAIL_TLE["time_limit_ms"]
    assert payload["memory_limit_mb"] == DETAIL_TLE["memory_limit_mb"]


def test_run_dry_judge_rejects_unsupported_language():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_AC_RESULT)
    outcome = _execute(
        stub, TOOL_RUN_DRY_JUDGE, {"language": "java", "code": "class Main {}", "stdin": ""}
    )
    assert outcome.ok is False
    assert stub.judge_requests == []


def test_run_dry_judge_rejects_missing_code():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_AC_RESULT)
    outcome = _execute(stub, TOOL_RUN_DRY_JUDGE, {"language": "python", "stdin": ""})
    assert outcome.ok is False
    assert stub.judge_requests == []


def test_dry_run_enforces_max_calls_cap():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_AC_RESULT)
    settings = make_settings(max_dry_run_calls=2)
    resolver = ServiceResolver(settings)
    judge = JudgeClient(settings, resolver, transport=stub.judge_transport())
    executor = ToolExecutor(settings, DETAIL_TLE, judge, "rid-cap")

    async def scenario():
        try:
            args = {"language": "python", "code": "print(1)", "stdin": ""}
            r1 = await executor.execute(TOOL_RUN_DRY_JUDGE, args)
            r2 = await executor.execute(TOOL_RUN_DRY_JUDGE, args)
            r3 = await executor.execute(TOOL_RUN_DRY_JUDGE, args)
            return r1, r2, r3
        finally:
            await judge.close()

    r1, r2, r3 = run(scenario())
    assert r1.ok is True
    assert r2.ok is True
    assert r3.ok is False
    assert "上限" in r3.summary
    assert len(stub.judge_requests) == 2
