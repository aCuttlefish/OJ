"""Redis 诊断缓存：Key 公式、命中跳过 LLM、仅终态读写、降级不写。"""

from __future__ import annotations

import hashlib

from conftest import (
    DETAIL_TLE,
    DRY_RUN_TLE_RESULT,
    DownstreamStub,
    app_client,
    build_app,
    event_names,
    make_settings,
    post_stream,
    run,
    tokens_text,
)

from app.service import compute_cache_key

HEADERS = {"X-User-Id": "2", "X-User-Role": "user"}


def test_cache_key_isolates_mode_model_and_failure_signature():
    detail = DETAIL_TLE
    question = "  为什么会超时？  "  # 前后空格应被 strip
    failed = detail["failed_case"]
    fail_sig = f"{failed['case_index']}:{failed['input']}:{failed['expected']}:{failed['actual']}"
    err_sig = (detail.get("error_output") or "").strip()
    expected_raw = (
        f"llm:fix:deepseek-chat:{detail['problem_id']}:{detail['language']}:{detail['status']}:"
        f"{detail['code'].strip()}:{question.strip()}:{fail_sig}:{err_sig}"
    )
    expected = "oj:ai:cache:" + hashlib.sha256(expected_raw.encode("utf-8")).hexdigest()
    assert compute_cache_key(detail, question, mode="llm", model="deepseek-chat") == expected
    # 诊断模式 fix 与 hint 必须隔离
    assert compute_cache_key(
        detail, question, mode="llm", model="deepseek-chat", diagnose_mode="fix"
    ) != compute_cache_key(
        detail, question, mode="llm", model="deepseek-chat", diagnose_mode="hint"
    )
    # 空白问题与空问题一致
    assert compute_cache_key(detail, "", mode="mock", model="mock") == compute_cache_key(
        detail, None, mode="mock", model="mock"
    )
    # Mock 与真实模型隔离，不同模型隔离
    assert compute_cache_key(detail, "", mode="mock", model="mock") != compute_cache_key(
        detail, "", mode="llm", model="deepseek-chat"
    )
    assert compute_cache_key(detail, "", mode="llm", model="deepseek-chat") != compute_cache_key(
        detail, "", mode="llm", model="gpt-4o"
    )
    # 失败用例变化后不复用旧诊断
    changed = dict(detail, failed_case={**failed, "case_index": failed["case_index"] + 1})
    assert compute_cache_key(detail, "", mode="llm", model="deepseek-chat") != compute_cache_key(
        changed, "", mode="llm", model="deepseek-chat"
    )


def test_cache_hit_stream_outputs_token_and_done_without_calling_llm():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_TLE_RESULT)
    app, settings, cache = build_app(stub)
    key = compute_cache_key(DETAIL_TLE, "", mode="mock", model="mock")
    cached_payload = {
        "analysis": "这是缓存的诊断结论。",
        "suggested_code": "print(1)",
        "tool_trace": [{"tool": "get_submission_context", "status": "ok", "time_ms": 1}],
        "mock": True,
    }

    async def scenario():
        await cache.set_json(key, cached_payload, 3600)
        async with app_client(app) as client:
            return await post_stream(client, {"submission_id": 1001, "stream": True}, HEADERS)

    status, _, events, _ = run(scenario())
    assert status == 200
    assert event_names(events) == ["token", "done"]
    assert events[0]["data"]["content"] == "这是缓存的诊断结论。"
    assert events[1]["data"] == {
        "cached": True,
        "mock": True,
        "mode": "fix",
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }
    # 命中缓存后不应该再调用沙箱
    assert stub.judge_requests == []


def test_cache_hit_non_stream_returns_cached_flag():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_TLE_RESULT)
    app, _, cache = build_app(stub)
    key = compute_cache_key(DETAIL_TLE, "", mode="mock", model="mock")
    cached_payload = {
        "analysis": "缓存结论",
        "suggested_code": "print(1)",
        "tool_trace": [],
        "mock": False,
    }

    async def scenario():
        await cache.set_json(key, cached_payload, 3600)
        async with app_client(app) as client:
            return await client.post(
                "/api/v1/ai/diagnose",
                json={"submission_id": 1001, "stream": False},
                headers=HEADERS,
            )

    response = run(scenario())
    body = response.json()
    assert response.status_code == 200
    assert body["code"] == 0
    data = body["data"]
    assert data["cached"] is True
    assert data["mock"] is False
    assert data["degraded"] is False
    assert data["analysis"] == "缓存结论"
    assert data["suggested_code"] == "print(1)"
    assert stub.judge_requests == []


def test_cache_written_after_first_diagnosis_and_reused():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_TLE_RESULT)
    app, _, cache = build_app(stub)
    key = compute_cache_key(DETAIL_TLE, "", mode="mock", model="mock")

    async def scenario():
        async with app_client(app) as client:
            first = await post_stream(client, {"submission_id": 1001, "stream": True}, HEADERS)
            second = await post_stream(client, {"submission_id": 1001, "stream": True}, HEADERS)
            return first, second

    (_, _, first_events, _), (_, _, second_events, _) = run(scenario())

    assert first_events[-1]["data"] == {
        "cached": False,
        "mock": True,
        "mode": "fix",
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }
    assert second_events[-1]["data"] == {
        "cached": True,
        "mock": True,
        "mode": "fix",
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }

    stored = cache.store.get(key)
    assert stored is not None
    payload, ttl = stored
    assert ttl == 3600
    assert set(payload) == {"analysis", "suggested_code", "tool_trace", "mock", "mode", "usage"}
    assert payload["mock"] is True
    # 缓存里的分析与流式输出的结论一致
    assert payload["analysis"] == tokens_text(first_events)
    # 第二次命中缓存，因此沙箱只被调用了一次
    assert len(stub.judge_requests) == 1


def test_non_terminal_submission_neither_reads_nor_writes_cache():
    detail = dict(DETAIL_TLE)
    detail["status"] = "JUDGING"
    detail["failed_case"] = None
    stub = DownstreamStub(detail=detail, dry_run=DRY_RUN_TLE_RESULT)
    app, _, cache = build_app(stub)
    key = compute_cache_key(detail, "", mode="mock", model="mock")
    stale = {
        "analysis": "不应该被读到的旧缓存",
        "suggested_code": "",
        "tool_trace": [],
        "mock": True,
    }

    async def scenario():
        await cache.set_json(key, stale, 3600)
        async with app_client(app) as client:
            result = await post_stream(client, {"submission_id": 1001, "stream": True}, HEADERS)
            return result

    _, _, events, _ = run(scenario())

    # 没有命中缓存：仍然真实走了两次工具调用
    assert [e for e in events if e["event"] == "tool_call"]
    assert events[-1]["data"]["cached"] is False
    # 也没有写入缓存：store 里仍是那条旧数据
    assert cache.store[key][0]["analysis"] == "不应该被读到的旧缓存"


def test_cache_disabled_by_settings_skips_cache():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_TLE_RESULT)
    settings = make_settings(ai_cache_enabled=False)
    app, _, cache = build_app(stub, settings=settings)

    async def scenario():
        async with app_client(app) as client:
            return await post_stream(client, {"submission_id": 1001, "stream": True}, HEADERS)

    run(scenario())
    assert cache.store == {}
