"""Nacos HTTP v1 注册 / 心跳 / 服务发现契约测试。"""

from __future__ import annotations

import json
from urllib.parse import parse_qs, urlparse

import httpx

from conftest import make_settings, run

from app.nacos import NacosClient
from app.resolver import ServiceResolver


class RecordingNacos:
    """伪 Nacos 服务端：记录请求并按需返回预设响应。"""

    def __init__(self, hosts: list[dict] | None = None, list_status: int = 200, beat_code: int = 10200):
        self.hosts = hosts if hosts is not None else []
        self.list_status = list_status
        self.beat_code = beat_code
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/nacos/v1/ns/instance":
            if request.method == "DELETE":
                return httpx.Response(200, text="ok")
            return httpx.Response(200, text="ok")
        if path == "/nacos/v1/ns/instance/beat":
            return httpx.Response(200, json={"clientBeatInterval": 5000, "code": self.beat_code})
        if path == "/nacos/v1/ns/instance/list":
            if self.list_status != 200:
                return httpx.Response(self.list_status, json={"code": self.list_status})
            return httpx.Response(200, json={"hosts": self.hosts})
        return httpx.Response(404, text="not found")

    def client(self, **overrides) -> tuple:
        settings = make_settings(discovery_mode="nacos", **overrides)
        return settings, NacosClient(settings, transport=httpx.MockTransport(self.handler))


def _query(request: httpx.Request) -> dict[str, str]:
    return {key: values[0] for key, values in parse_qs(urlparse(str(request.url)).query).items()}


def test_register_uses_bare_service_name_and_omits_empty_namespace():
    fake = RecordingNacos()
    _, client = fake.client()

    async def scenario():
        return await client.register("ai-agent", "172.18.0.9", 8082)

    assert run(scenario()) is True
    request = [r for r in fake.requests if r.url.path == "/nacos/v1/ns/instance"][0]
    assert request.method == "POST"
    params = _query(request)
    assert params["serviceName"] == "ai-agent", "query 里必须是裸服务名，不是 DEFAULT_GROUP@@ai-agent"
    assert params["groupName"] == "DEFAULT_GROUP"
    assert params["ephemeral"] == "true"
    assert params["ip"] == "172.18.0.9"
    assert params["port"] == "8082"
    assert "namespaceId" not in params, "namespaceId 为空时不传"


def test_public_namespace_is_normalized_to_empty():
    fake = RecordingNacos()
    _, client = fake.client(nacos_namespace="public")
    assert client.namespace == ""

    async def scenario():
        return await client.register("ai-agent", "172.18.0.9", 8082)

    run(scenario())
    request = [r for r in fake.requests if r.url.path == "/nacos/v1/ns/instance"][0]
    assert "namespaceId" not in _query(request)


def test_namespace_is_sent_when_set():
    fake = RecordingNacos()
    _, client = fake.client(nacos_namespace="dev-ns")

    async def scenario():
        return await client.register("ai-agent", "172.18.0.9", 8082)

    run(scenario())
    request = [r for r in fake.requests if r.url.path == "/nacos/v1/ns/instance"][0]
    assert _query(request)["namespaceId"] == "dev-ns"


def test_beat_payload_contains_frozen_fields():
    fake = RecordingNacos()
    _, client = fake.client()

    async def scenario():
        return await client.beat("ai-agent", "172.18.0.9", 8082)

    ok, code = run(scenario())
    assert ok is True
    assert code == 10200

    request = [r for r in fake.requests if r.url.path == "/nacos/v1/ns/instance/beat"][0]
    assert request.method == "PUT"
    params = _query(request)
    assert params["serviceName"] == "ai-agent"
    assert params["groupName"] == "DEFAULT_GROUP"
    beat = json.loads(params["beat"])
    assert beat["ip"] == "172.18.0.9"
    assert beat["port"] == 8082
    assert beat["cluster"] == "DEFAULT"
    assert beat["serviceName"] == "DEFAULT_GROUP@@ai-agent"
    assert beat["weight"] == 1
    assert beat["scheduled"] is True
    assert "clusterName" not in beat


def test_beat_20404_signals_re_register():
    fake = RecordingNacos(beat_code=20404)
    _, client = fake.client()

    async def scenario():
        return await client.beat("ai-agent", "172.18.0.9", 8082)

    ok, code = run(scenario())
    assert ok is False
    assert code == 20404


def test_beat_non_200_is_failure():
    settings = make_settings(discovery_mode="nacos")
    transport = httpx.MockTransport(lambda request: httpx.Response(500, text="boom"))
    client = NacosClient(settings, transport=transport)

    async def scenario():
        return await client.beat("ai-agent", "172.18.0.9", 8082)

    ok, _ = run(scenario())
    assert ok is False


def test_list_instances_filters_healthy_and_enabled():
    hosts = [
        {"ip": "10.0.0.1", "port": 8083, "healthy": True, "enabled": True},
        {"ip": "10.0.0.2", "port": 8083, "healthy": False, "enabled": True},
        {"ip": "10.0.0.3", "port": 8083, "healthy": True, "enabled": False},
    ]
    fake = RecordingNacos(hosts=hosts)
    _, client = fake.client()

    async def scenario():
        return await client.list_instances("judge-worker")

    instances = run(scenario())
    assert [instance["ip"] for instance in instances] == ["10.0.0.1"]


def test_list_instances_404_is_treated_as_empty():
    fake = RecordingNacos(list_status=404)
    _, client = fake.client()

    async def scenario():
        return await client.list_instances("judge-worker")

    assert run(scenario()) == []


def test_resolver_round_robins_over_judge_replicas():
    hosts = [
        {"ip": "10.0.0.1", "port": 8083, "healthy": True, "enabled": True},
        {"ip": "10.0.0.2", "port": 8083, "healthy": True, "enabled": True},
    ]
    fake = RecordingNacos(hosts=hosts)
    settings, client = fake.client()

    class Registry:
        def __init__(self) -> None:
            self.client = client

    resolver = ServiceResolver(settings, Registry())

    async def scenario():
        return [await resolver.base_url("judge-worker") for _ in range(4)]

    urls = run(scenario())
    assert urls == [
        "http://10.0.0.1:8083",
        "http://10.0.0.2:8083",
        "http://10.0.0.1:8083",
        "http://10.0.0.2:8083",
    ]
    # 第一次之后走 5s 本地缓存，不会每次都打 Nacos
    list_requests = [r for r in fake.requests if r.url.path == "/nacos/v1/ns/instance/list"]
    assert len(list_requests) == 1


def test_static_mode_uses_env_urls():
    settings = make_settings(discovery_mode="static")
    resolver = ServiceResolver(settings, None)

    async def scenario():
        problem = await resolver.base_url("problem-submission")
        judge = await resolver.base_url("judge-worker")
        return problem, judge

    problem, judge = run(scenario())
    assert problem == "http://problem-submission:8081"
    assert judge == "http://judge-worker:8083"
