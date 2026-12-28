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
    assert events[-1]["data"] == {
        "cached": False,
        "mock": False,
        "mode": "fix",
        "provider": "deepseek",
        "model": "deepseek-chat",
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }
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


def test_unverified_suggested_code_appends_warning_note():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_AC_RESULT)
    backend = ScriptedBackend(
        [
            make_tool_call_chunks("call_ctx", "get_submission_context", {"submission_id": 1001}),
            make_token_chunks(FINAL_ANSWER),
        ]
    )
    app, _, _ = build_app(stub, settings=_llm_settings(), llm_backend=backend)

    async def scenario():
        async with app_client(app) as client:
            return await post_stream(client, {"submission_id": 1001, "stream": True}, HEADERS)

    status, _, events, _ = run(scenario())
    assert status == 200
    assert events[-1]["event"] == "done"
    assert "尚未经过沙箱试运行验证" in tokens_text(events)


def test_mid_round_failure_adds_clean_divider_before_fallback():
    from app.llm import LLMBackend, LLMError

    class PartialThenFailBackend(LLMBackend):
        def __init__(self):
            self.calls = 0

        async def open_stream(self, messages, tools=None):
            self.calls += 1
            if self.calls == 1:
                for chunk in make_token_chunks("先分析一下思路"):
                    yield chunk
                for chunk in make_tool_call_chunks(
                    "call_ctx", "get_submission_context", {"submission_id": 1001}
                ):
                    yield chunk
                return
            raise LLMError("APITimeoutError: round 2 timed out")

    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_AC_RESULT)
    app, _, cache = build_app(stub, settings=_llm_settings(), llm_backend=PartialThenFailBackend())

    async def scenario():
        async with app_client(app) as client:
            return await post_stream(client, {"submission_id": 1001, "stream": True}, HEADERS)

    status, _, events, _ = run(scenario())
    assert status == 200
    assert events[-1]["event"] == "error"
    text = tokens_text(events)
    assert "先分析一下思路" in text
    assert "后续模型推理超时或异常" in text
    assert "基础错因分析" in text
    assert cache.store == {}


def test_concurrent_same_key_coalesces_to_single_llm_call():
    import asyncio
    from app.llm import LLMBackend

    class SlowOnceBackend(LLMBackend):
        def __init__(self):
            self.calls = 0

        async def open_stream(self, messages, tools=None):
            self.calls += 1
            if self.calls == 1:
                await asyncio.sleep(0.08)
                for chunk in make_tool_call_chunks(
                    "call_ctx", "get_submission_context", {"submission_id": 1001}
                ):
                    yield chunk
                return
            for chunk in make_token_chunks("并发合并后的诊断结果"):
                yield chunk

    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_AC_RESULT)
    backend = SlowOnceBackend()
    app, _, _ = build_app(stub, settings=_llm_settings(), llm_backend=backend)

    async def scenario():
        async with app_client(app) as client:
            return await asyncio.gather(
                client.post("/api/v1/ai/diagnose", json={"submission_id": 1001, "stream": False}, headers=HEADERS),
                client.post("/api/v1/ai/diagnose", json={"submission_id": 1001, "stream": False}, headers=HEADERS),
            )

    r1, r2 = run(scenario())
    d1, d2 = r1.json()["data"], r2.json()["data"]
    assert backend.calls == 2  # 1 tool call round + 1 final round (single LLM execution!)
    assert sorted([d1["cached"], d2["cached"]]) == [False, True]
    assert d1["analysis"] == d2["analysis"] == "并发合并后的诊断结果"


def test_hint_mode_omits_suggested_code_and_uses_hint_prompt():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_AC_RESULT)
    hint_answer = (
        "你可以先检查一下外层和内层循环的复杂度。\n"
        "```python\n"
        "# 不应该被提取为 suggested_code\n"
        "print(1)\n"
        "```"
    )
    backend = ScriptedBackend(
        [
            make_tool_call_chunks("call_ctx", "get_submission_context", {"submission_id": 1001}),
            make_token_chunks(hint_answer),
        ]
    )
    app, _, _ = build_app(stub, settings=_llm_settings(), llm_backend=backend)

    async def scenario():
        async with app_client(app) as client:
            return await client.post(
                "/api/v1/ai/diagnose",
                json={"submission_id": 1001, "mode": "hint", "stream": False},
                headers=HEADERS,
            )

    response = run(scenario())
    body = response.json()
    assert response.status_code == 200
    assert body["code"] == 0
    data = body["data"]
    assert data["mode"] == "hint"
    assert data["suggested_code"] == ""
    assert "尚未经过沙箱试运行验证" not in data["analysis"]
    sys_prompt = backend.messages_history[0][0]["content"]
    assert "严禁" in sys_prompt
    assert "启发式导师" in sys_prompt


def test_hint_mode_caps_dry_run_calls_to_one():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_AC_RESULT)
    backend = ScriptedBackend(
        [
            make_tool_call_chunks("call_ctx", "get_submission_context", {"submission_id": 1001}),
            make_tool_call_chunks(
                "call_dry_1",
                "run_dry_judge",
                {"language": "python", "code": "print(1)", "stdin": "1\n"},
            ),
            make_tool_call_chunks(
                "call_dry_2",
                "run_dry_judge",
                {"language": "python", "code": "print(2)", "stdin": "2\n"},
            ),
            make_token_chunks("思考一下输入变大时循环执行了多少次？"),
        ]
    )
    app, _, _ = build_app(stub, settings=_llm_settings(), llm_backend=backend)

    async def scenario():
        async with app_client(app) as client:
            return await post_stream(
                client,
                {"submission_id": 1001, "mode": "hint", "stream": True},
                HEADERS,
            )

    _, _, events, _ = run(scenario())
    assert len(stub.judge_requests) == 1
    tool_results = [e["data"] for e in events if e["event"] == "tool_result"]
    assert any("上限" in item["summary"] for item in tool_results)


def test_multi_turn_history_forwards_turns_and_skips_cache():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_AC_RESULT)
    backend = ScriptedBackend([make_token_chunks("Python int 是任意精度，不会溢出。")])
    app, _, cache = build_app(stub, settings=_llm_settings(), llm_backend=backend)

    history = [
        {"role": "user", "content": f"turn-{i}"}
        if i % 2 == 0
        else {"role": "assistant", "content": f"reply-{i}"}
        for i in range(8)
    ]

    async def scenario():
        async with app_client(app) as client:
            return await client.post(
                "/api/v1/ai/diagnose",
                json={
                    "submission_id": 1001,
                    "user_question": "10^18 会溢出吗？",
                    "history": history,
                    "stream": False,
                },
                headers=HEADERS,
            )

    response = run(scenario())
    body = response.json()
    assert response.status_code == 200
    assert body["data"]["cached"] is False
    assert "不会溢出" in body["data"]["analysis"]
    # 追问请求不写缓存
    assert cache.store == {}
    sent = backend.messages_history[0]
    assert sent[0]["role"] == "system"
    # history 被裁剪为最后 6 条
    assert [m["content"] for m in sent[1:-1]] == [f"{'turn' if i % 2 == 0 else 'reply'}-{i}" for i in range(2, 8)]
    assert "10^18 会溢出吗？" in sent[-1]["content"]


def test_token_usage_accumulated_and_exported_to_metrics():
    from app.llm import StreamChunk, TokenUsage, _convert_chunk
    from types import SimpleNamespace

    # 先验证尾帧 choices=[] 时仍能正确解析 usage
    tail = SimpleNamespace(
        choices=[],
        usage=SimpleNamespace(prompt_tokens=11, completion_tokens=7, total_tokens=18),
    )
    parsed = _convert_chunk(tail)
    assert parsed.usage == TokenUsage(prompt_tokens=11, completion_tokens=7, total_tokens=18)

    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_AC_RESULT)
    backend = ScriptedBackend(
        [
            make_tool_call_chunks("call_ctx", "get_submission_context", {"submission_id": 1001})
            + [StreamChunk(usage=TokenUsage(prompt_tokens=120, completion_tokens=30, total_tokens=150))],
            make_token_chunks("修复建议")
            + [StreamChunk(usage=TokenUsage(prompt_tokens=200, completion_tokens=50, total_tokens=250))],
        ]
    )
    app, _, _ = build_app(stub, settings=_llm_settings(), llm_backend=backend)

    async def scenario():
        async with app_client(app) as client:
            before = await client.get("/metrics")
            status, _, events, _ = await post_stream(
                client, {"submission_id": 1001, "stream": True}, HEADERS
            )
            after = await client.get("/metrics")
            return before.text, status, events, after.text

    def _counter_val(metrics_text: str, token_type: str) -> float:
        prefix = f'ai_llm_tokens_total{{type="{token_type}"}} '
        for line in metrics_text.splitlines():
            if line.startswith(prefix):
                return float(line[len(prefix) :].strip())
        return 0.0

    before_txt, status, events, after_txt = run(scenario())
    assert status == 200
    assert events[-1]["data"]["usage"] == {
        "prompt_tokens": 320,
        "completion_tokens": 80,
        "total_tokens": 400,
    }
    assert _counter_val(after_txt, "prompt") - _counter_val(before_txt, "prompt") == 320.0
    assert _counter_val(after_txt, "completion") - _counter_val(before_txt, "completion") == 80.0


def test_singleflight_follower_degrades_when_leader_stays_inflight(monkeypatch):
    import asyncio
    from app.service import compute_cache_key

    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_AC_RESULT)
    backend = ScriptedBackend([make_token_chunks("不应被调用")])
    app, settings, _ = build_app(stub, settings=_llm_settings(), llm_backend=backend)
    key = compute_cache_key(
        DETAIL_TLE, "", mode="llm", model=settings.llm_model, diagnose_mode="fix"
    )

    real_wait_for = asyncio.wait_for

    async def fast_timeout(aw, timeout=None):
        if timeout and timeout >= 30.0:
            raise asyncio.TimeoutError()
        return await real_wait_for(aw, timeout=timeout)

    monkeypatch.setattr(asyncio, "wait_for", fast_timeout)

    async def scenario():
        async with app_client(app) as client:
            is_leader, leader_fut = app.state.runtime.service.acquire_flight(key)
            assert is_leader is True
            try:
                resp = await client.post(
                    "/api/v1/ai/diagnose",
                    json={"submission_id": 1001, "stream": False},
                    headers=HEADERS,
                )
                return resp
            finally:
                app.state.runtime.service.finish_flight(key, leader_fut, None)

    resp = run(scenario())
    body = resp.json()
    assert resp.status_code == 200
    assert body["code"] == 50302
    assert body["data"]["degraded"] is True
    assert backend.messages_history == []  # 未重复调用 LLM
