"""动态大模型配置管理：支持多模型切换（DeepSeek / Qwen 等）与 Nacos 配置热更新。

安全原则：
- Nacos 配置（如 ``ai-agent-llm.json``）推荐只保存 ``api_key_env``（环境变量名），
  不把明文 API Key 放进控制台；真实密钥仍由容器环境变量注入。
- 轮询读取到非法 JSON 或缺少字段时保留上一份有效配置，不影响线上服务。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
from dataclasses import dataclass
from typing import Any

from .config import Settings
from .envelope import CODE_BAD_REQUEST, ApiError
from .llm import LLMBackend, OpenAIBackend, UnavailableBackend
from .nacos import NacosClient

logger = logging.getLogger("ai_agent.llm_config")

_DEFAULT_LABELS = {
    "deepseek": "DeepSeek Chat",
    "qwen": "通义千问 Qwen-Plus",
}


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    label: str
    base_url: str
    model: str
    api_key: str
    api_key_env: str = ""

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    def public_info(self) -> dict[str, Any]:
        """仅返回不含密钥的展示字段，供前端模型下拉框使用。"""
        return {
            "id": self.id,
            "label": self.label,
            "model": self.model,
            "available": self.available,
        }


@dataclass(frozen=True)
class DynamicLLMConfig:
    default_provider: str
    mock_mode: bool
    timeout_seconds: float
    max_tokens: int
    providers: dict[str, ProviderSpec]
    source: str = "env"
    revision: str = ""


@dataclass(frozen=True)
class ResolvedLLM:
    provider_id: str
    label: str
    model: str
    mock_mode: bool
    timeout_seconds: float
    backend: LLMBackend | None


def _env_key_lookup(env_name: str, settings: Settings) -> str:
    name = (env_name or "").strip()
    if not name:
        return ""
    if name == "LLM_API_KEY":
        return settings.llm_api_key or os.getenv("LLM_API_KEY", "").strip()
    if name in {"QWEN_API_KEY", "Qwen_API_KEY"}:
        return (
            settings.qwen_api_key
            or os.getenv("QWEN_API_KEY", "").strip()
            or os.getenv("Qwen_API_KEY", "").strip()
        )
    return os.getenv(name, "").strip()


def _build_env_config(settings: Settings) -> DynamicLLMConfig:
    providers: dict[str, ProviderSpec] = {
        "deepseek": ProviderSpec(
            id="deepseek",
            label=_DEFAULT_LABELS["deepseek"],
            base_url=settings.llm_base_url,
            model=settings.llm_model,
            api_key=settings.llm_api_key,
            api_key_env="LLM_API_KEY",
        )
    }
    if settings.qwen_api_key or settings.llm_default_provider == "qwen":
        providers["qwen"] = ProviderSpec(
            id="qwen",
            label=_DEFAULT_LABELS["qwen"],
            base_url=settings.qwen_base_url,
            model=settings.qwen_model,
            api_key=settings.qwen_api_key,
            api_key_env="QWEN_API_KEY",
        )
    default_provider = settings.llm_default_provider
    if default_provider not in providers:
        default_provider = "deepseek"
    return DynamicLLMConfig(
        default_provider=default_provider,
        mock_mode=settings.llm_mock_mode,
        timeout_seconds=settings.llm_timeout_seconds,
        max_tokens=settings.llm_max_tokens,
        providers=providers,
        source="env",
        revision="env",
    )


class LLMConfigManager:
    """管理当前生效的大模型配置与按需创建的 OpenAI 兼容客户端缓存。"""

    def __init__(
        self,
        settings: Settings,
        nacos_client: NacosClient | None = None,
        injected_backend: LLMBackend | None = None,
    ) -> None:
        self.settings = settings
        self.nacos_client = nacos_client
        self._injected_backend = injected_backend
        self._base_config = _build_env_config(settings)
        self._current = self._base_config
        self._clients: dict[tuple[str, str, str, float, int], OpenAIBackend] = {}
        self._poll_task: asyncio.Task | None = None
        self._stop_event = asyncio.Event()

    @property
    def current(self) -> DynamicLLMConfig:
        return self._current

    def apply_json(self, raw: str, *, source: str = "nacos") -> bool:
        """解析并原子切换动态配置；内容非法时保留上一份有效配置。"""
        text = (raw or "").strip()
        if not text:
            return False
        revision = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
        if revision == self._current.revision and self._current.source == source:
            return False
        try:
            data = json.loads(text)
        except ValueError as exc:
            logger.warning("忽略非法动态模型配置（JSON 解析失败）：%s", exc)
            return False
        if not isinstance(data, dict):
            logger.warning("忽略非法动态模型配置：顶层必须是 JSON 对象")
            return False

        # 解析 providers 字典
        providers: dict[str, ProviderSpec] = {}
        raw_providers = data.get("providers")
        if raw_providers is not None:
            if not isinstance(raw_providers, dict) or not raw_providers:
                logger.warning("忽略非法动态模型配置：providers 必须为非空对象")
                return False
            for raw_id, item in raw_providers.items():
                pid = str(raw_id or "").strip().lower()
                if not pid or not isinstance(item, dict):
                    continue
                base_url = str(item.get("base_url") or "").strip().rstrip("/")
                model = str(item.get("model") or "").strip()
                if not base_url or not model:
                    logger.warning("跳过不完整的模型配置项 provider=%s", pid)
                    continue
                label = str(item.get("label") or _DEFAULT_LABELS.get(pid) or model).strip()
                api_key_env = str(item.get("api_key_env") or "").strip()
                direct_key = str(item.get("api_key") or "").strip()
                api_key = direct_key or _env_key_lookup(api_key_env, self.settings)
                if not api_key and pid in self._base_config.providers:
                    # 未显式指定密钥时继承环境变量兜底
                    api_key = self._base_config.providers[pid].api_key
                providers[pid] = ProviderSpec(
                    id=pid,
                    label=label,
                    base_url=base_url,
                    model=model,
                    api_key=api_key,
                    api_key_env=api_key_env,
                )
        if not providers:
            providers = dict(self._base_config.providers)

        default_provider = str(
            data.get("default_provider") or self._base_config.default_provider
        ).strip().lower()
        if default_provider not in providers:
            default_provider = next(iter(providers))

        mock_mode = (
            bool(data["mock_mode"])
            if "mock_mode" in data and isinstance(data["mock_mode"], bool)
            else self._base_config.mock_mode
        )
        try:
            timeout_seconds = float(data.get("timeout_seconds", self._base_config.timeout_seconds))
            if timeout_seconds <= 0:
                timeout_seconds = self._base_config.timeout_seconds
        except (TypeError, ValueError):
            timeout_seconds = self._base_config.timeout_seconds
        try:
            max_tokens = int(data.get("max_tokens", self._base_config.max_tokens))
            if max_tokens <= 0:
                max_tokens = self._base_config.max_tokens
        except (TypeError, ValueError):
            max_tokens = self._base_config.max_tokens

        self._current = DynamicLLMConfig(
            default_provider=default_provider,
            mock_mode=mock_mode,
            timeout_seconds=timeout_seconds,
            max_tokens=max_tokens,
            providers=providers,
            source=source,
            revision=revision,
        )
        logger.info(
            "动态模型配置已热更新 source=%s rev=%s default=%s mock=%s providers=%s",
            source,
            revision,
            default_provider,
            mock_mode,
            list(providers.keys()),
        )
        return True

    async def refresh_once(self) -> bool:
        if self.nacos_client is None or not self.settings.nacos_config_data_id:
            return False
        raw = await self.nacos_client.get_config(
            self.settings.nacos_config_data_id, self.settings.nacos_group
        )
        if raw is None:
            return False
        return self.apply_json(raw, source="nacos")

    async def _poll_loop(self) -> None:
        interval = max(1.0, self.settings.nacos_config_poll_seconds)
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=interval)
                return
            except asyncio.TimeoutError:
                pass
            try:
                await self.refresh_once()
            except Exception as exc:  # pragma: no cover - 轮询异常不终止后台任务
                logger.warning("轮询 Nacos 动态配置异常：%s", exc)

    async def start(self) -> None:
        if self.nacos_client is None or not self.settings.nacos_config_data_id:
            return
        self._stop_event.clear()
        await self.refresh_once()
        self._poll_task = asyncio.create_task(self._poll_loop(), name="nacos-llm-config-poll")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._poll_task is not None:
            self._poll_task.cancel()
            try:
                await self._poll_task
            except asyncio.CancelledError:
                pass
            self._poll_task = None
        for client in list(self._clients.values()):
            close = getattr(client, "close", None)
            if callable(close):
                await close()
        self._clients.clear()

    def public_models_payload(self) -> dict[str, Any]:
        cfg = self._current
        return {
            "default_provider": cfg.default_provider,
            "mock_mode": cfg.mock_mode,
            "config_source": cfg.source,
            "models": [spec.public_info() for spec in cfg.providers.values()],
        }

    def resolve(self, requested_provider: str | None = None) -> ResolvedLLM:
        """根据请求指定的 provider（或默认配置）解析本次诊断使用的后端。"""
        cfg = self._current
        req = (requested_provider or "").strip().lower()
        if not req or req == "auto":
            pid = cfg.default_provider
        else:
            pid = req
        spec = cfg.providers.get(pid)
        if spec is None:
            raise ApiError(400, CODE_BAD_REQUEST, f"不支持的模型提供方：{requested_provider}")

        if self._injected_backend is not None:
            return ResolvedLLM(
                provider_id=spec.id,
                label=spec.label,
                model=spec.model,
                mock_mode=cfg.mock_mode,
                timeout_seconds=cfg.timeout_seconds,
                backend=self._injected_backend,
            )

        if cfg.mock_mode:
            return ResolvedLLM(
                provider_id=spec.id,
                label=spec.label,
                model="mock",
                mock_mode=True,
                timeout_seconds=cfg.timeout_seconds,
                backend=None,
            )

        if not spec.api_key:
            return ResolvedLLM(
                provider_id=spec.id,
                label=spec.label,
                model=spec.model,
                mock_mode=False,
                timeout_seconds=cfg.timeout_seconds,
                backend=UnavailableBackend(f"模型 {spec.id} 未配置 API Key，无法调用云端大模型"),
            )

        cache_key = (spec.base_url, spec.api_key, spec.model, cfg.timeout_seconds, cfg.max_tokens)
        client = self._clients.get(cache_key)
        if client is None:
            try:
                client = OpenAIBackend(
                    base_url=spec.base_url,
                    api_key=spec.api_key,
                    model=spec.model,
                    timeout_seconds=cfg.timeout_seconds,
                    max_tokens=cfg.max_tokens,
                )
            except Exception as exc:  # pragma: no cover - 依赖缺失等极端情况
                return ResolvedLLM(
                    provider_id=spec.id,
                    label=spec.label,
                    model=spec.model,
                    mock_mode=False,
                    timeout_seconds=cfg.timeout_seconds,
                    backend=UnavailableBackend(f"无法初始化 OpenAI 客户端：{exc}"),
                )
            self._clients[cache_key] = client

        return ResolvedLLM(
            provider_id=spec.id,
            label=spec.label,
            model=spec.model,
            mock_mode=False,
            timeout_seconds=cfg.timeout_seconds,
            backend=client,
        )
