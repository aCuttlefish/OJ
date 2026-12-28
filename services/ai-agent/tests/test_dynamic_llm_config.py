"""动态 LLM 配置与多模型切换测试（Nacos 配置热更新、/api/v1/ai/models、provider 路由与缓存隔离）。"""

from __future__ import annotations

import json

from conftest import (
    DETAIL_TLE,
    DRY_RUN_TLE_RESULT,
    DownstreamStub,
    ScriptedBackend,
    app_client,
    build_app,
    make_settings,
    run,
)

from app.llm import StreamChunk
from app.llm_config import LLMConfigManager
from app.service import compute_cache_key

HEADERS = {"X-User-Id": "2", "X-User-Role": "user"}


class FakeNacosConfigClient:
    def __init__(self, content: str | None) -> None:
        self.content = content
        self.calls = 0

    async def get_config(self, data_id: str, group: str | None = None) -> str | None:
        self.calls += 1
        return self.content


def test_models_endpoint_requires_auth_and_hides_secrets():
    settings = make_settings(
        llm_api_key="sk-secret-deepseek-123",
        qwen_api_key="sk-secret-qwen-456",
        llm_mock_mode=False,
    )
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_TLE_RESULT)
    app, _, _ = build_app(stub, settings=settings)

    async def scenario():
        async with app_client(app) as client:
            unauth = await client.get("/api/v1/ai/models")
            ok = await client.get("/api/v1/ai/models", headers=HEADERS)
            return unauth, ok

    unauth, ok = run(scenario())
    assert unauth.status_code == 401
    assert ok.status_code == 200
    body = ok.json()
    assert body["code"] == 0
    data = body["data"]
    assert data["default_provider"] == "deepseek"
    assert data["config_source"] == "env"
    ids = [m["id"] for m in data["models"]]
    assert ids == ["deepseek", "qwen"]
    assert all(m["available"] is True for m in data["models"])
    raw_text = ok.text
    assert "sk-secret" not in raw_text


def test_nacos_config_hot_reload_and_invalid_json_keeps_last_good():
    settings = make_settings(
        llm_api_key="sk-ds-env",
        qwen_api_key="sk-qw-env",
        llm_mock_mode=False,
    )
    nacos_payload = json.dumps(
        {
            "default_provider": "qwen",
            "mock_mode": False,
            "timeout_seconds": 30,
            "max_tokens": 1024,
            "providers": {
                "deepseek": {
                    "label": "DeepSeek Chat",
                    "base_url": "https://api.deepseek.com/v1",
                    "model": "deepseek-chat",
                    "api_key_env": "LLM_API_KEY",
                },
                "qwen": {
                    "label": "通义千问 Qwen-Plus",
                    "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                    "model": "qwen-plus",
                    "api_key_env": "QWEN_API_KEY",
                },
            },
        }
    )
    nacos_client = FakeNacosConfigClient(nacos_payload)
    mgr = LLMConfigManager(settings, nacos_client=nacos_client)

    changed = run(mgr.refresh_once())
    assert changed is True
    assert mgr.current.source == "nacos"
    assert mgr.current.default_provider == "qwen"
    assert mgr.current.providers["qwen"].api_key == "sk-qw-env"
    assert mgr.current.providers["deepseek"].api_key == "sk-ds-env"

    # 同样内容重复轮询返回 False（无变化）
    assert run(mgr.refresh_once()) is False

    # 非法 JSON 不覆盖当前有效配置
    nacos_client.content = "{bad json"
    assert run(mgr.refresh_once()) is False
    assert mgr.current.default_provider == "qwen"
    assert mgr.current.timeout_seconds == 30.0


def test_diagnose_provider_override_unknown_error_and_model_cache_isolation():
    stub = DownstreamStub(detail=DETAIL_TLE, dry_run=DRY_RUN_TLE_RESULT)
    settings = make_settings(
        llm_mock_mode=False,
        llm_api_key="sk-ds-env",
        qwen_api_key="sk-qw-env",
    )
    fake_llm = ScriptedBackend(
        [
            [StreamChunk(content="来自模型的诊断结果")],
            [StreamChunk(content="来自千问的诊断结果")],
        ]
    )
    app, _, cache = build_app(stub, settings=settings, llm_backend=fake_llm)

    async def scenario():
        async with app_client(app) as client:
            bad = await client.post(
                "/api/v1/ai/diagnose",
                json={"submission_id": 1001, "stream": False, "provider": "unknown"},
                headers=HEADERS,
            )
            r_ds = await client.post(
                "/api/v1/ai/diagnose",
                json={"submission_id": 1001, "stream": False, "provider": "deepseek"},
                headers=HEADERS,
            )
            r_qw = await client.post(
                "/api/v1/ai/diagnose",
                json={"submission_id": 1001, "stream": False, "provider": "qwen"},
                headers=HEADERS,
            )
            return bad, r_ds, r_qw

    bad, r_ds, r_qw = run(scenario())
    assert bad.status_code == 400
    assert bad.json()["code"] == 40001

    ds_data = r_ds.json()["data"]
    qw_data = r_qw.json()["data"]
    assert ds_data["provider"] == "deepseek"
    assert ds_data["model"] == "deepseek-chat"
    assert qw_data["provider"] == "qwen"
    assert qw_data["model"] == "qwen-plus"
    assert ds_data["cached"] is False
    assert qw_data["cached"] is False

    # 确认两个模型写入了不同的 Redis 缓存 Key
    ds_key = compute_cache_key(DETAIL_TLE, "", mode="llm", model="deepseek-chat")
    qw_key = compute_cache_key(DETAIL_TLE, "", mode="llm", model="qwen-plus")
    assert ds_key != qw_key
    assert ds_key in cache.store
    assert qw_key in cache.store
