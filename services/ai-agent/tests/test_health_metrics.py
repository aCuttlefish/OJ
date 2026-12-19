"""/health 与 /metrics 契约测试。"""

from __future__ import annotations

from conftest import (
    DETAIL_TLE,
    DRY_RUN_TLE_RESULT,
    DownstreamStub,
    app_client,
    build_app,
    post_stream,
    run,
)

from app.cache import MemoryCache

HEADERS = {"X-User-Id": "2", "X-User-Role": "user"}


def test_health_returns_flat_json_when_dependencies_ok():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_TLE_RESULT)
    app, _, _ = build_app(stub)

    async def scenario():
        async with app_client(app) as client:
            return await client.get("/health")

    response = run(scenario())
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "ai-agent"
    assert body["dependencies"]["redis"] == "ok"
    # static 模式下不应出现 nacos 依赖
    assert "nacos" not in body["dependencies"]
    # 扁平 JSON：没有标准信封包裹
    assert "code" not in body


def test_health_returns_200_degraded_when_redis_down():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_TLE_RESULT)
    app, _, _ = build_app(stub, cache=MemoryCache(healthy=False))

    async def scenario():
        async with app_client(app) as client:
            return await client.get("/health")

    response = run(scenario())
    assert response.status_code == 200, "Redis 是可降级依赖，仍应返回 200"
    body = response.json()
    assert body["status"] == "degraded"
    assert body["dependencies"]["redis"] == "down"


def test_metrics_exposes_required_prometheus_series():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_TLE_RESULT)
    app, _, _ = build_app(stub)

    async def scenario():
        async with app_client(app) as client:
            await post_stream(client, {"submission_id": 1001, "stream": True}, HEADERS)
            return await client.get("/metrics")

    response = run(scenario())
    assert response.status_code == 200
    text = response.text

    assert "http_requests_total" in text
    assert "http_request_duration_seconds" in text
    assert "ai_diagnose_requests_total" in text
    assert "ai_cache_hits_total" in text
    assert "ai_llm_request_duration_seconds" in text
    assert "ai_llm_degraded_total" in text
    assert "ai_tool_calls_total" in text
    # path 标签使用路由模板而非真实 ID
    assert 'path="/api/v1/ai/diagnose"' in text
    assert 'tool="get_submission_context"' in text
    assert 'tool="run_dry_judge"' in text
