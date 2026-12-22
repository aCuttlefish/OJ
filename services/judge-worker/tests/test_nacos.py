"""Nacos HTTP v1 注册/心跳/发现与配置归一化测试（使用 httpx.MockTransport 与假客户端）。"""

from __future__ import annotations

import ipaddress
import json

import httpx
import pytest
from conftest import make_settings, wait_until

from app.config import ConfigError, Settings, normalize_namespace, strip_http_scheme
from app.nacos import NacosClient, NacosRegistry


def nacos_settings(**overrides) -> Settings:
    defaults = dict(
        discovery_mode="nacos",
        nacos_addr="nacos:8848",
        nacos_namespace="",
        register_ip="10.0.0.5",
        nacos_heartbeat_seconds=0.02,
    )
    defaults.update(overrides)
    return make_settings(**defaults)


def make_client(handler, **overrides) -> NacosClient:
    return NacosClient(nacos_settings(**overrides), transport=httpx.MockTransport(handler))


class FakeNacosClient:
    def __init__(self, register_results=None, beat_results=None) -> None:
        self.register_results = list(register_results or [])
        self.beat_results = list(beat_results or [])
        self.registers: list[tuple] = []
        self.beats: list[tuple] = []
        self.deregisters: list[tuple] = []
        self.closed = False

    def register(self, service, ip, port):
        self.registers.append((service, ip, port))
        return self.register_results.pop(0) if self.register_results else True

    def beat(self, service, ip, port):
        self.beats.append((service, ip, port))
        return self.beat_results.pop(0) if self.beat_results else (True, 10200)

    def deregister(self, service, ip, port):
        self.deregisters.append((service, ip, port))
        return True

    def close(self):
        self.closed = True


# --------------------------------------------------------------------------- #
# 配置解析
# --------------------------------------------------------------------------- #
def test_settings_from_env_normalizes_nacos_addr_and_public_namespace(monkeypatch):
    monkeypatch.setenv("DISCOVERY_MODE", "nacos")
    monkeypatch.setenv("NACOS_ADDR", "http://nacos:8848/")
    monkeypatch.setenv("NACOS_NAMESPACE", "public")
    monkeypatch.setenv("SERVICE_PORT", "9001")
    monkeypatch.setenv("JUDGE_CONCURRENCY", "2")
    settings = Settings.from_env()
    assert settings.nacos_addr == "nacos:8848"
    assert settings.nacos_namespace == ""
    assert settings.namespace == ""
    assert settings.use_nacos is True
    assert settings.service_port == 9001
    assert settings.judge_concurrency == 2


def test_settings_from_env_rejects_invalid_discovery_mode(monkeypatch):
    monkeypatch.setenv("DISCOVERY_MODE", "consul")
    with pytest.raises(ConfigError):
        Settings.from_env()


def test_settings_from_env_rejects_invalid_concurrency(monkeypatch):
    monkeypatch.setenv("JUDGE_CONCURRENCY", "0")
    with pytest.raises(ConfigError):
        Settings.from_env()


def test_namespace_helpers():
    assert normalize_namespace("public") == ""
    assert normalize_namespace("PUBLIC") == ""
    assert normalize_namespace("ns-1") == "ns-1"
    assert strip_http_scheme("http://nacos:8848/") == "nacos:8848"
    assert strip_http_scheme("https://10.0.0.2:8848") == "10.0.0.2:8848"


def test_rabbitmq_url_quotes_special_characters():
    settings = Settings(
        rabbitmq_user="oj_mq",
        rabbitmq_password="p@ss/1",
        rabbitmq_host="rabbitmq",
        rabbitmq_port=5672,
        rabbitmq_vhost="/",
    )
    assert settings.rabbitmq_url == "amqp://oj_mq:p%40ss%2F1@rabbitmq:5672/%2F"
    no_password = Settings(rabbitmq_user="oj_mq", rabbitmq_password="", rabbitmq_host="rabbitmq")
    assert no_password.rabbitmq_url == "amqp://oj_mq@rabbitmq:5672/%2F"


# --------------------------------------------------------------------------- #
# NacosClient HTTP 契约
# --------------------------------------------------------------------------- #
def test_register_uses_bare_service_name_and_omits_empty_namespace():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["path"] = request.url.path
        captured["params"] = dict(request.url.params)
        return httpx.Response(200, text="ok")

    client = make_client(handler)
    assert client.register("judge-worker", "10.0.0.5", 8083) is True
    assert captured["method"] == "POST"
    assert captured["path"] == "/nacos/v1/ns/instance"
    params = captured["params"]
    assert params["serviceName"] == "judge-worker"
    assert params["groupName"] == "DEFAULT_GROUP"
    assert params["ip"] == "10.0.0.5"
    assert params["port"] == "8083"
    assert params["ephemeral"] == "true"
    assert "namespaceId" not in params
    client.close()


def test_register_includes_namespace_when_configured():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["params"] = dict(request.url.params)
        return httpx.Response(200, text="ok")

    client = make_client(handler, nacos_namespace="ns-1")
    assert client.register("judge-worker", "10.0.0.5", 8083) is True
    assert captured["params"]["namespaceId"] == "ns-1"
    client.close()


def test_register_returns_false_on_non_200_or_non_ok_body():
    failing_status = make_client(lambda request: httpx.Response(500, text="boom"))
    assert failing_status.register("judge-worker", "10.0.0.5", 8083) is False
    failing_status.close()

    failing_body = make_client(lambda request: httpx.Response(200, text="false"))
    assert failing_body.register("judge-worker", "10.0.0.5", 8083) is False
    failing_body.close()


def test_beat_payload_contains_all_required_fields():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["path"] = request.url.path
        captured["params"] = dict(request.url.params)
        return httpx.Response(200, json={"code": 10200, "clientBeatInterval": 5000})

    client = make_client(handler)
    ok, code = client.beat("judge-worker", "10.0.0.5", 8083)
    assert ok is True
    assert code == 10200
    assert captured["method"] == "PUT"
    assert captured["path"] == "/nacos/v1/ns/instance/beat"
    params = captured["params"]
    assert params["serviceName"] == "judge-worker"
    assert params["groupName"] == "DEFAULT_GROUP"
    beat = json.loads(params["beat"])
    assert beat == {
        "cluster": "DEFAULT",
        "ip": "10.0.0.5",
        "port": 8083,
        "serviceName": "DEFAULT_GROUP@@judge-worker",
        "weight": 1,
        "scheduled": True,
    }
    client.close()


def test_beat_code_20404_or_non_200_returns_false():
    not_found = make_client(lambda request: httpx.Response(200, json={"code": 20404}))
    assert not_found.beat("judge-worker", "10.0.0.5", 8083) == (False, 20404)
    not_found.close()

    http_error = make_client(lambda request: httpx.Response(500, text="boom"))
    assert http_error.beat("judge-worker", "10.0.0.5", 8083) == (False, None)
    http_error.close()


def test_list_instances_404_is_empty_and_filters_healthy_enabled():
    empty = make_client(lambda request: httpx.Response(404))
    assert empty.list_instances("problem-submission") == []
    empty.close()

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/nacos/v1/ns/instance/list"
        assert request.url.params["serviceName"] == "problem-submission"
        return httpx.Response(
            200,
            json={
                "hosts": [
                    {"ip": "10.0.0.1", "port": 8081, "healthy": True, "enabled": True},
                    {"ip": "10.0.0.2", "port": 8081, "healthy": False, "enabled": True},
                    {"ip": "10.0.0.3", "port": 8081, "healthy": True, "enabled": False},
                    {"ip": "10.0.0.4", "port": 8081},
                ]
            },
        )

    client = make_client(handler)
    hosts = client.list_instances("problem-submission")
    assert hosts == [{"ip": "10.0.0.1", "port": 8081, "healthy": True, "enabled": True}]
    client.close()


def test_deregister_http_call():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["path"] = request.url.path
        captured["params"] = dict(request.url.params)
        return httpx.Response(200, text="ok")

    client = make_client(handler)
    assert client.deregister("judge-worker", "10.0.0.5", 8083) is True
    assert captured["method"] == "DELETE"
    assert captured["path"] == "/nacos/v1/ns/instance"
    assert captured["params"]["serviceName"] == "judge-worker"
    assert captured["params"]["ip"] == "10.0.0.5"
    assert captured["params"]["port"] == "8083"
    assert captured["params"]["ephemeral"] == "true"
    client.close()


# --------------------------------------------------------------------------- #
# NacosRegistry 后台线程行为
# --------------------------------------------------------------------------- #
def test_registry_retries_register_until_success_then_beats_and_deregisters():
    settings = nacos_settings(register_ip="10.0.0.5", nacos_heartbeat_seconds=0.02)
    fake = FakeNacosClient(register_results=[False, False, True])
    registry = NacosRegistry(settings, client=fake)
    registry.register_retry_initial_seconds = 0.01

    registry.start()
    try:
        assert wait_until(lambda: registry.registered and len(fake.beats) >= 1, timeout=3.0)
    finally:
        registry.stop()

    assert len(fake.registers) == 3
    assert all(item == ("judge-worker", "10.0.0.5", 8083) for item in fake.registers)
    assert len(fake.beats) >= 1
    assert fake.deregisters == [("judge-worker", "10.0.0.5", 8083)]
    assert fake.closed is True
    assert registry.registered is False


def test_registry_reregisters_immediately_when_beat_reports_20404():
    settings = nacos_settings(register_ip="10.0.0.5", nacos_heartbeat_seconds=0.02)
    fake = FakeNacosClient(beat_results=[(False, 20404)])
    registry = NacosRegistry(settings, client=fake)
    registry.register_retry_initial_seconds = 0.01

    registry.start()
    try:
        assert wait_until(
            lambda: len(fake.registers) >= 2 and len(fake.beats) >= 2 and registry.registered,
            timeout=3.0,
        )
    finally:
        registry.stop()

    assert len(fake.registers) >= 2


def test_registry_skips_deregister_when_disabled():
    settings = nacos_settings(
        register_ip="10.0.0.5", nacos_heartbeat_seconds=0.02, nacos_deregister_on_exit=False
    )
    fake = FakeNacosClient()
    registry = NacosRegistry(settings, client=fake)

    registry.start()
    try:
        assert wait_until(lambda: registry.registered, timeout=3.0)
    finally:
        registry.stop()

    assert fake.deregisters == []
    assert fake.closed is True


def test_registry_falls_back_when_register_ip_invalid():
    registry = NacosRegistry(nacos_settings(register_ip="not-an-ip"), client=FakeNacosClient())
    ipaddress.ip_address(registry.ip)  # 不抛异常即合法
    assert registry.ip != "not-an-ip"
    registry.stop()
