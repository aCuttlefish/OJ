"""/internal/v1/judge/dry-run、/health、/metrics 接口契约测试。"""

from __future__ import annotations

import pytest
from conftest import TEST_TOKEN, FakeConsumer, app_client, make_settings

from app.config import (
    STATUS_AC,
    STATUS_CE,
    STATUS_RE,
    STATUS_TLE,
    STATUS_WA,
)
from app.main import create_app

DRY_RUN_URL = "/internal/v1/judge/dry-run"
AUTH = {"X-Internal-Token": TEST_TOKEN}

PY_ADD = "a, b = map(int, input().split())\nprint(a + b)\n"
CPP_ADD = (
    "#include <iostream>\n"
    "int main(){long long a,b;std::cin>>a>>b;std::cout<<a+b<<\"\\n\";return 0;}\n"
)


def make_client(settings=None, consumer=None):
    consumer = consumer if consumer is not None else FakeConsumer()
    app = create_app(settings or make_settings(), consumer=consumer)
    return app, consumer


def post_dry_run(client, payload, headers=None):
    return client.post(DRY_RUN_URL, json=payload, headers=AUTH if headers is None else headers)


# --------------------------------------------------------------------------- #
# 鉴权
# --------------------------------------------------------------------------- #
def test_dry_run_requires_valid_internal_token():
    app, _ = make_client()
    payload = {"language": "python", "code": "print(1)\n"}
    with app_client(app) as client:
        no_token = client.post(DRY_RUN_URL, json=payload)
        bad_token = client.post(DRY_RUN_URL, json=payload, headers={"X-Internal-Token": "wrong"})
    for response in (no_token, bad_token):
        assert response.status_code == 403
        body = response.json()
        assert body["code"] == 40301
        assert "request_id" in body
        assert body["data"] == {}


def test_dry_run_checks_token_before_body_validation():
    """内部令牌校验先于请求体校验：未带令牌即使请求体非法也返回 403 + 40301。"""
    app, _ = make_client()
    with app_client(app) as client:
        response = client.post(DRY_RUN_URL, json={"language": "java"})
    assert response.status_code == 403
    assert response.json()["code"] == 40301


def test_dry_run_rejects_when_server_token_not_configured():
    app, _ = make_client(make_settings(internal_api_token=""))
    with app_client(app) as client:
        response = client.post(
            DRY_RUN_URL,
            json={"language": "python", "code": "print(1)\n"},
            headers={"X-Internal-Token": ""},
        )
    assert response.status_code == 403
    assert response.json()["code"] == 40301


# --------------------------------------------------------------------------- #
# 正常判题（恒为 HTTP 200 + code 0）
# --------------------------------------------------------------------------- #
def test_dry_run_python_ac_and_request_id_passthrough():
    app, _ = make_client()
    payload = {
        "language": "python",
        "code": PY_ADD,
        "stdin": "1 2\n",
        "expected_output": "3\n",
    }
    with app_client(app) as client:
        response = post_dry_run(client, payload, headers={**AUTH, "X-Request-Id": "req-abc-123"})
    assert response.status_code == 200
    assert response.headers.get("x-request-id") == "req-abc-123"
    body = response.json()
    assert body["code"] == 0
    assert body["message"] == "ok"
    assert body["request_id"] == "req-abc-123"
    data = body["data"]
    assert data["status"] == STATUS_AC
    assert data["stdout"] == "3\n"
    assert data["stderr"] == ""
    assert isinstance(data["time_ms"], int) and data["time_ms"] >= 0
    assert isinstance(data["memory_kb"], int) and data["memory_kb"] > 0
    assert set(data.keys()) == {"status", "stdout", "stderr", "time_ms", "memory_kb"}


def test_dry_run_cpp_ac_with_custom_limits():
    app, _ = make_client()
    payload = {
        "language": "cpp",
        "code": CPP_ADD,
        "stdin": "7 8\n",
        "expected_output": "15\n",
        "time_limit_ms": 1000,
        "memory_limit_mb": 128,
    }
    with app_client(app) as client:
        response = post_dry_run(client, payload)
    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 0
    assert body["data"]["status"] == STATUS_AC
    assert body["data"]["stdout"] == "15\n"


@pytest.mark.parametrize(
    "extra",
    [{}, {"expected_output": None}, {"expected_output": ""}],
)
def test_dry_run_skips_output_compare_when_expected_output_missing_or_empty(extra):
    app, _ = make_client()
    payload = {"language": "python", "code": "print('anything')\n", **extra}
    with app_client(app) as client:
        response = post_dry_run(client, payload)
    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 0
    data = body["data"]
    assert data["status"] == STATUS_AC
    assert data["stdout"] == "anything\n"


def test_dry_run_wa_when_output_mismatch():
    app, _ = make_client()
    payload = {
        "language": "python",
        "code": "print('actual')\n",
        "expected_output": "expected\n",
    }
    with app_client(app) as client:
        response = post_dry_run(client, payload)
    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 0
    assert body["data"]["status"] == STATUS_WA
    assert body["data"]["stdout"] == "actual\n"


def test_dry_run_reports_tle_re_ce_with_http_200_and_code_0():
    app, _ = make_client()
    scenarios = [
        ({"language": "python", "code": "while True:\n    pass\n", "time_limit_ms": 1000}, STATUS_TLE),
        ({"language": "python", "code": "print(1/0)\n"}, STATUS_RE),
        ({"language": "python", "code": "def broken(:\n    pass\n"}, STATUS_CE),
        ({"language": "cpp", "code": "int main( {\n"}, STATUS_CE),
    ]
    with app_client(app) as client:
        for payload, expected_status in scenarios:
            response = post_dry_run(client, payload)
            assert response.status_code == 200, payload
            body = response.json()
            assert body["code"] == 0, payload
            assert body["data"]["status"] == expected_status, payload
            assert body["data"]["stderr"] != "", payload


def test_dry_run_stdin_defaults_to_empty_string():
    app, _ = make_client()
    payload = {
        "language": "python",
        "code": "import sys\nprint(len(sys.stdin.read()))\n",
        "expected_output": "0\n",
    }
    with app_client(app) as client:
        response = post_dry_run(client, payload)
    assert response.status_code == 200
    assert response.json()["data"]["status"] == STATUS_AC


# --------------------------------------------------------------------------- #
# 参数校验：HTTP 400 + code 40001（绝不是 FastAPI 默认 422）
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "payload",
    [
        {"code": "print(1)\n"},                                   # 缺少 language
        {"language": "python"},                                   # 缺少 code
        {"language": "python", "code": ""},                       # 空代码
        {"language": "python", "code": "   \n\t"},                # 纯空白代码
        {"language": "java", "code": "print(1)\n"},               # 不支持的语言
        {"language": "Python", "code": "print(1)\n"},             # 必须严格小写
        {"language": "python", "code": "print(1)\n", "time_limit_ms": 0},
        {"language": "python", "code": "print(1)\n", "time_limit_ms": -5},
        {"language": "python", "code": "print(1)\n", "time_limit_ms": "1000"},
        {"language": "python", "code": "print(1)\n", "memory_limit_mb": 0},
        {"language": "python", "code": "print(1)\n", "memory_limit_mb": -1},
        {"language": "python", "code": 123},
        {"language": "python", "code": "print(1)\n", "stdin": ["1"]},
        {"language": "python", "code": "print(1)\n", "expected_output": 123},
    ],
)
def test_dry_run_invalid_params_return_400_and_40001(payload):
    app, _ = make_client()
    with app_client(app) as client:
        response = post_dry_run(client, payload)
    assert response.status_code == 400, payload
    body = response.json()
    assert body["code"] == 40001, payload
    assert "request_id" in body
    assert "message" in body


def test_dry_run_code_over_max_bytes_returns_400_and_40001():
    app, _ = make_client(make_settings(judge_max_code_bytes=64))
    payload = {"language": "python", "code": "print(1)\n" + "#" * 100}
    with app_client(app) as client:
        response = post_dry_run(client, payload)
    assert response.status_code == 400
    body = response.json()
    assert body["code"] == 40001
    assert "code" in body["message"]


def test_dry_run_code_exactly_at_max_bytes_is_accepted():
    code = "print(1)\n"
    app, _ = make_client(make_settings(judge_max_code_bytes=len(code.encode("utf-8"))))
    with app_client(app) as client:
        response = post_dry_run(client, {"language": "python", "code": code})
    assert response.status_code == 200
    assert response.json()["data"]["status"] == STATUS_AC


# --------------------------------------------------------------------------- #
# /health 与 /metrics
# --------------------------------------------------------------------------- #
def test_health_returns_flat_json_ok_when_rabbitmq_connected():
    consumer = FakeConsumer(connected=True)
    app, _ = make_client(consumer=consumer)
    with app_client(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body == {
        "status": "ok",
        "service": "judge-worker",
        "dependencies": {"rabbitmq": "ok"},
    }
    assert "code" not in body  # 扁平 JSON，无标准信封
    assert consumer.started == 1
    assert consumer.stopped == 1


def test_health_returns_503_down_when_rabbitmq_disconnected():
    consumer = FakeConsumer(connected=False)
    app, _ = make_client(consumer=consumer)
    with app_client(app) as client:
        response = client.get("/health")
    assert response.status_code == 503
    body = response.json()
    assert body == {
        "status": "down",
        "service": "judge-worker",
        "dependencies": {"rabbitmq": "down"},
    }


def test_metrics_exposes_required_prometheus_series():
    app, _ = make_client()
    with app_client(app) as client:
        post_dry_run(client, {"language": "python", "code": "print(1)\n"})
        post_dry_run(
            client,
            {"language": "python", "code": "print(2)\n", "expected_output": "3\n"},
        )
        response = client.get("/metrics")
    assert response.status_code == 200
    text = response.text
    assert "http_requests_total" in text
    assert "http_request_duration_seconds" in text
    assert "oj_judge_tasks_total" in text
    # path 标签必须是路由模板，不能是真实路径
    assert 'path="/internal/v1/judge/dry-run"' in text
    assert 'status="200"' in text
    assert 'oj_judge_tasks_total{status="AC"}' in text
    assert 'oj_judge_tasks_total{status="WA"}' in text


def test_unknown_route_returns_404_envelope():
    app, _ = make_client()
    with app_client(app) as client:
        response = client.get("/no-such-route")
    assert response.status_code == 404
    body = response.json()
    assert body["code"] == 40401
    assert "request_id" in body
