"""Mock 模式端到端：两次工具调用 + SSE 事件流 + 非流式信封。"""

from __future__ import annotations

from conftest import (
    DETAIL_TLE,
    DRY_RUN_TLE_RESULT,
    DownstreamStub,
    app_client,
    build_app,
    event_names,
    parse_sse,
    post_stream,
    run,
    tokens_text,
)

HEADERS = {"X-User-Id": "2", "X-User-Role": "user", "X-Request-Id": "req-mock-1"}


def test_mock_mode_runs_both_tools_and_streams_sse():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_TLE_RESULT)
    app, _, cache = build_app(stub)

    async def scenario():
        async with app_client(app) as client:
            return await post_stream(
                client,
                {"submission_id": 1001, "user_question": "为什么会超时？", "stream": True},
                HEADERS,
            )

    status, headers, events, body = run(scenario())

    # —— HTTP 层 ——
    assert status == 200
    assert headers["content-type"].startswith("text/event-stream")
    assert headers["cache-control"] == "no-cache"
    assert headers["x-accel-buffering"] == "no"
    assert headers["x-request-id"] == "req-mock-1"

    # —— 事件顺序：tool_call → tool_result → tool_call → tool_result → token… → done ——
    names = event_names(events)
    assert names[:4] == ["tool_call", "tool_result", "tool_call", "tool_result"]
    assert "token" in names
    assert names[-1] == "done"
    assert names.count("tool_call") == 2
    assert names.count("tool_result") == 2

    # —— 第一次工具调用：复用前置已拉取的上下文 ——
    first_call = events[0]["data"]
    assert first_call["tool"] == "get_submission_context"
    assert first_call["args"] == {"submission_id": 1001}
    assert "TLE" in events[1]["data"]["summary"]

    # —— 第二次工具调用：真实调用判题沙箱 ——
    dry_call = events[2]["data"]
    assert dry_call["tool"] == "run_dry_judge"
    assert dry_call["args"]["language"] == "python"
    assert dry_call["args"]["stdin"] == "200000\n"
    assert dry_call["args"]["expected_output"] == "17984"
    assert dry_call["args"]["time_limit_ms"] == 1000
    assert dry_call["args"]["memory_limit_mb"] == 256
    assert "status=TLE" in events[3]["data"]["summary"]

    # —— 流式结论与结束事件 ——
    text = tokens_text(events)
    assert "错因定位" in text
    assert "沙箱验证" in text
    assert events[-1]["data"] == {
        "cached": False,
        "mock": True,
        "mode": "fix",
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }

    # —— 下游调用校验 ——
    assert len(stub.problem_requests) == 1, "上下文只应拉取一次（工具内不再重复请求）"
    assert len(stub.judge_requests) == 1, "run_dry_judge 应真实调用一次 judged 沙箱"
    judge_call = stub.judge_requests[0]
    assert judge_call["method"] == "POST"
    assert judge_call["path"] == "/internal/v1/judge/dry-run"
    assert judge_call["headers"]["x-internal-token"] == "unit-test-internal-token"
    assert judge_call["headers"]["x-request-id"] == "req-mock-1"
    assert judge_call["json"]["expected_output"] == "17984"
    assert judge_call["json"]["stdin"] == "200000\n"

    # —— 终态提交：结果写入缓存（供后续命中）——
    assert len(cache.store) == 1

    # —— 每一帧都是合法 SSE（event + data 成对出现）——
    assert parse_sse(body) == events


def test_mock_mode_non_stream_returns_contract_envelope():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_TLE_RESULT)
    app, _, _ = build_app(stub)

    async def scenario():
        async with app_client(app) as client:
            return await client.post(
                "/api/v1/ai/diagnose",
                json={"submission_id": 1001, "user_question": "", "stream": False},
                headers=HEADERS,
            )

    response = run(scenario())
    assert response.status_code == 200
    body = response.json()

    assert body["code"] == 0
    assert body["message"] == "ok"
    assert body["request_id"] == "req-mock-1"
    data = body["data"]
    assert set(data) == {
        "analysis",
        "suggested_code",
        "tool_trace",
        "cached",
        "mock",
        "degraded",
        "mode",
        "usage",
    }
    assert data["mock"] is True
    assert data["cached"] is False
    assert data["degraded"] is False
    assert data["mode"] == "fix"
    assert data["usage"] == {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    assert data["suggested_code"] == ""
    assert "错因定位" in data["analysis"]
    assert [item["tool"] for item in data["tool_trace"]] == [
        "get_submission_context",
        "run_dry_judge",
    ]
    assert all(item["status"] == "ok" for item in data["tool_trace"])
    assert all(isinstance(item["time_ms"], int) for item in data["tool_trace"])


def test_mock_mode_without_failed_case_uses_sample_and_omits_expected_output():
    detail = dict(DETAIL_TLE)
    detail["status"] = "AC"
    detail["failed_case"] = None
    detail["passed_cases"] = 6
    stub = DownstreamStub(detail=detail, dry_run={"status": "AC", "stdout": "4\n", "stderr": "", "time_ms": 20, "memory_kb": 9000})
    app, _, _ = build_app(stub)

    async def scenario():
        async with app_client(app) as client:
            return await post_stream(client, {"submission_id": 1001, "stream": True}, HEADERS)

    _, _, events, _ = run(scenario())
    dry_call = [e for e in events if e["event"] == "tool_call"][1]["data"]
    # 没有失败用例时退回题目样例
    assert dry_call["args"]["stdin"] == "10\n"
    assert dry_call["args"]["expected_output"] == "4\n"
    # 沙箱确实被调用
    assert len(stub.judge_requests) == 1
    assert stub.judge_requests[0]["json"]["expected_output"] == "4\n"
