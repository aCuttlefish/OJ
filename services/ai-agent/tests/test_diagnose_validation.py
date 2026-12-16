"""前置校验与错误码：40001 / 40101 / 40301 / 40401 必须严格按冻结顺序返回。"""

from __future__ import annotations

from conftest import (
    DETAIL_TLE,
    DRY_RUN_TLE_RESULT,
    DownstreamStub,
    app_client,
    build_app,
    run,
)


def _post(stub: DownstreamStub, payload: dict, headers: dict | None = None):
    app, _, _ = build_app(stub)

    async def scenario():
        async with app_client(app) as client:
            return await client.post(
                "/api/v1/ai/diagnose",
                json=payload,
                headers=headers if headers is not None else {"X-User-Id": "2"},
            )

    return run(scenario())


def test_missing_submission_id_returns_400_envelope_not_422():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_TLE_RESULT)
    response = _post(stub, {"user_question": "hello"}, {"X-User-Id": "2"})

    assert response.status_code == 400, "FastAPI 默认的 422 必须被全局异常处理器改成 400"
    body = response.json()
    assert body["code"] == 40001
    assert "参数校验失败" in body["message"]
    assert "request_id" in body


def test_non_integer_submission_id_returns_400():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_TLE_RESULT)
    response = _post(stub, {"submission_id": "abc"}, {"X-User-Id": "2"})
    assert response.status_code == 400
    assert response.json()["code"] == 40001


def test_non_positive_submission_id_returns_400():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_TLE_RESULT)
    response = _post(stub, {"submission_id": 0}, {"X-User-Id": "2"})
    assert response.status_code == 400
    assert response.json()["code"] == 40001


def test_missing_user_id_returns_401():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_TLE_RESULT)
    response = _post(stub, {"submission_id": 1001}, {})
    assert response.status_code == 401
    assert response.json()["code"] == 40101
    # 认证失败时不应该去请求下游提交上下文
    assert stub.problem_requests == []


def test_invalid_user_id_returns_401():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_TLE_RESULT)
    for bad in ("abc", "0", "-3", "1.5", "  "):
        response = _post(stub, {"submission_id": 1001}, {"X-User-Id": bad})
        assert response.status_code == 401, f"X-User-Id={bad!r} 应该返回 401"
        assert response.json()["code"] == 40101
    assert stub.problem_requests == []


def test_submission_not_found_returns_404_before_streaming():
    stub = DownstreamStub(detail=None, dry_run=DRY_RUN_TLE_RESULT)
    response = _post(stub, {"submission_id": 1001, "stream": True}, {"X-User-Id": "2"})

    assert response.status_code == 404
    assert response.json()["code"] == 40401
    assert "text/event-stream" not in response.headers.get("content-type", "")
    assert len(stub.problem_requests) == 1
    assert stub.judge_requests == []


def test_diagnosing_someone_elses_submission_returns_403():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_TLE_RESULT)
    response = _post(
        stub,
        {"submission_id": 1001, "stream": True},
        {"X-User-Id": "3", "X-User-Role": "user"},
    )

    assert response.status_code == 403
    assert response.json()["code"] == 40301
    assert "text/event-stream" not in response.headers.get("content-type", "")
    assert stub.judge_requests == [], "越权请求不应该触发沙箱调用"


def test_admin_can_diagnose_others_submission():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_TLE_RESULT)
    app, _, _ = build_app(stub)

    async def scenario():
        async with app_client(app) as client:
            return await client.post(
                "/api/v1/ai/diagnose",
                json={"submission_id": 1001, "stream": False},
                headers={"X-User-Id": "9", "X-User-Role": "admin"},
            )

    response = run(scenario())
    assert response.status_code == 200
    assert response.json()["code"] == 0


def test_downstream_failure_returns_50001():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_TLE_RESULT, problem_status=500)
    response = _post(stub, {"submission_id": 1001}, {"X-User-Id": "2"})
    assert response.status_code == 500
    assert response.json()["code"] == 50001


def test_unknown_route_uses_envelope():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_TLE_RESULT)
    app, _, _ = build_app(stub)

    async def scenario():
        async with app_client(app) as client:
            return await client.get("/api/v1/ai/does-not-exist")

    response = run(scenario())
    assert response.status_code == 404
    assert response.json()["code"] == 40401
