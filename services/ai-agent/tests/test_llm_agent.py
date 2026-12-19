"""真实 LLM 模式：多轮流式 Tool Calling 闭环 + 50302 降级协议。"""

from __future__ import annotations

from conftest import (
    DETAIL_TLE,
    DRY_RUN_AC_RESULT,
    DownstreamStub,
    FailingBackend,
    ScriptedBackend,
    app_client,
    build_app,
    event_names,
    make_settings,
    make_token_chunks,
    make_tool_call_chunks,
    post_stream,
    run,
    tokens_text,
)

HEADERS = {"X-User-Id": "2", "X-User-Role": "user"}

FINAL_ANSWER = (
    "错因：你的试除法是 O(N^2)，在 n=200000 时会超时。\n"
    "修复方式：改用筛法。\n"
    "```python\n"
    "n = int(input())\n"
    "print(17984)\n"
    "```\n"
    "上面这段代码已在沙箱中验证通过。"
)


def _llm_settings(**overrides):
    return make_settings(llm_mock_mode=False, llm_api_key="sk-test-key", **overrides)


def test_real_llm_mode_tool_loop_streams_tokens_and_events():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_AC_RESULT)
    backend = ScriptedBackend(
        [
            make_tool_call_chunks("call_ctx", "get_submission_context", {"submission_id": 1001}),
            make_tool_call_chunks(
                "call_dry",
                "run_dry_judge",
                {
                    "language": "python",
                    "code": "n = int(input())\nprint(17984)\n",
                    "stdin": "200000\n",
                    "expected_output": "17984\n",
                },
            ),
            make_token_chunks(FINAL_ANSWER),
        ]
    )
    app, _, cache = build_app(stub, settings=_llm_settings(), llm_backend=backend)

    async def scenario():
        async with app_client(app) as client:
            return await post_stream(
                client,
                {"submission_id": 1001, "user_question": "为什么会超时？", "stream": True},
                HEADERS,
            )

    status, _, events, _ = run(scenario())

    assert status == 200
    names = event_names(events)
    assert names[:4] == ["tool_call", "tool_result", "tool_call", "tool_result"]
    assert names[-1] == "done"
    assert events[-1]["data"] == {"cached": False, "mock": False}
    assert tokens_text(events) == FINAL_ANSWER

    # 模型确实先拿到两个工具定义
    assert backend.tools_seen and backend.tools_seen[0] is not None
    tool_names = {tool["function"]["name"] for tool in backend.tools_seen[0]}
    assert tool_names == {"get_submission_context", "run_dry_judge"}

    # 初始 Prompt 只给 submission_id 与用户问题，不提前塞题目与代码全文
    first_messages = backend.messages_history[0]
    assert first_messages[0]["role"] == "system"
    assert first_messages[1]["role"] == "user"
    assert "1001" in first_messages[1]["content"]
    assert "为什么会超时？" in first_messages[1]["content"]
    assert "def count" not in first_messages[1]["content"], "初始 Prompt 不应包含用户代码全文"
    assert "Count Primes" not in first_messages[1]["content"], "初始 Prompt 不应包含题目描述"

    # 第二轮请求时，工具结果已经回填进消息历史
    second_messages = backend.messages_history[1]
    assert any(message["role"] == "tool" for message in second_messages)
    tool_message = [m for m in second_messages if m["role"] == "tool"][0]
    assert tool_message["tool_call_id"] == "call_ctx"
    assert "status" in tool_message["content"] or "TLE" in tool_message["content"]

    # 沙箱被真实调用了一次
    assert len(stub.judge_requests) == 1
    # 结论写入缓存
    assert len(cache.store) == 1


def test_real_llm_mode_non_stream_returns_suggested_code():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_AC_RESULT)
    backend = ScriptedBackend(
        [
            make_tool_call_chunks("call_ctx", "get_submission_context", {"submission_id": 1001}),
            make_tool_call_chunks(
                "call_dry",
                "run_dry_judge",
                {"language": "python", "code": "print(17984)", "stdin": "200000\n"},
            ),
            make_token_chunks(FINAL_ANSWER),
        ]
    )
    app, _, _ = build_app(stub, settings=_llm_settings(), llm_backend=backend)

    async def scenario():
        async with app_client(app) as client:
            return await client.post(
                "/api/v1/ai/diagnose",
                json={"submission_id": 1001, "stream": False},
                headers=HEADERS,
            )

    response = run(scenario())
    body = response.json()
    data = body["data"]
    assert body["code"] == 0
    assert data["mock"] is False
    assert data["cached"] is False
    assert data["degraded"] is False
    assert data["analysis"] == FINAL_ANSWER
    assert data["suggested_code"] == "n = int(input())\nprint(17984)"
    assert [item["tool"] for item in data["tool_trace"]] == [
        "get_submission_context",
        "run_dry_judge",
    ]


def test_real_llm_mode_stops_after_max_tool_rounds():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_AC_RESULT)
    backend = ScriptedBackend(
        [
            make_tool_call_chunks("call_1", "get_submission_context", {"submission_id": 1001}),
            make_tool_call_chunks("call_2", "get_submission_context", {"submission_id": 1001}),
            make_tool_call_chunks("call_3", "get_submission_context", {"submission_id": 1001}),
        ]
    )
    app, _, _ = build_app(stub, settings=_llm_settings(max_tool_rounds=2), llm_backend=backend)

    async def scenario():
        async with app_client(app) as client:
            return await post_stream(client, {"submission_id": 1001, "stream": True}, HEADERS)

    _, _, events, _ = run(scenario())

    # 只允许两轮工具调用，防止模型死循环
    assert len(backend.messages_history) == 2
    assert events[-1]["event"] == "done"
    text = tokens_text(events)
    assert "已达到最大工具调用轮次" in text
    # 兜底结论里包含规则化错因分析
    assert "基础错因分析" in text


def test_llm_timeout_degrades_in_stream_mode():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_AC_RESULT)
    app, _, cache = build_app(
        stub, settings=_llm_settings(), llm_backend=FailingBackend("APITimeoutError: timed out")
    )

    async def scenario():
        async with app_client(app) as client:
            return await post_stream(client, {"submission_id": 1001, "stream": True}, HEADERS)

    status, _, events, _ = run(scenario())

    assert status == 200
    names = event_names(events)
    assert "done" not in names, "降级后不能再发 done"
    assert names[0] == "token", "必须先输出至少一条规则化 token"
    assert names[-1] == "error"
    error = events[-1]["data"]
    assert error == {
        "code": 50302,
        "message": "LLM服务超时或限流，已返回基础错因分析",
        "degraded": True,
    }
    text = tokens_text(events)
    assert "基础错因分析" in text
    assert "TLE" in text
    # 降级结果不写缓存
    assert cache.store == {}


def test_llm_timeout_degrades_in_non_stream_mode():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_AC_RESULT)
    app, _, cache = build_app(
        stub, settings=_llm_settings(), llm_backend=FailingBackend("RateLimitError: 429")
    )

    async def scenario():
        async with app_client(app) as client:
            return await client.post(
                "/api/v1/ai/diagnose",
                json={"submission_id": 1001, "stream": False},
                headers=HEADERS,
            )

    response = run(scenario())
    body = response.json()

    # 契约：降级仍返回 HTTP 200，业务码 50302（避免误触发网关熔断）
    assert response.status_code == 200
    assert body["code"] == 50302
    assert body["message"] == "llm degraded"
    data = body["data"]
    assert data["degraded"] is True
    assert data["cached"] is False
    assert data["mock"] is False
    assert data["suggested_code"] == ""
    assert "基础错因分析" in data["analysis"]
    assert cache.store == {}


def test_missing_api_key_degrades_instead_of_crashing():
    """LLM_MOCK_MODE=false 但没配 API Key：直接走规则降级，不发外网请求。"""
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_AC_RESULT)
    settings = make_settings(llm_mock_mode=False, llm_api_key="")
    app, _, _ = build_app(stub, settings=settings)

    async def scenario():
        async with app_client(app) as client:
            return await client.post(
                "/api/v1/ai/diagnose",
                json={"submission_id": 1001, "stream": False},
                headers=HEADERS,
            )

    response = run(scenario())
    assert response.status_code == 200
    assert response.json()["code"] == 50302
    assert response.json()["data"]["degraded"] is True
