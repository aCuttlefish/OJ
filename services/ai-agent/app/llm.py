"""OpenAI 兼容大模型客户端（异步流式 Tool Calling）。

- 使用 ``AsyncOpenAI(base_url=LLM_BASE_URL, api_key=LLM_API_KEY, timeout=LLM_TIMEOUT_SECONDS)``；
- ``max_retries=0``：不让 SDK 在后台静默重试拖延降级时间，超时/限流应尽快走 50302 规则降级；
- 所有底层异常统一包装成 ``LLMError``，由 Agent 层统一捕获并降级。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

from .config import Settings

logger = logging.getLogger("ai_agent.llm")


class LLMError(RuntimeError):
    """大模型调用失败（超时、鉴权失败、限流、连接错误等）。"""


@dataclass
class ToolCallDelta:
    index: int = 0
    id: str | None = None
    name: str | None = None
    arguments: str | None = None


@dataclass
class TokenUsage:
    """大模型单次或累计 Token 用量。"""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0

    def add(self, other: "TokenUsage") -> None:
        self.prompt_tokens += max(0, int(other.prompt_tokens or 0))
        self.completion_tokens += max(0, int(other.completion_tokens or 0))
        added_total = int(other.total_tokens or 0)
        if added_total > 0:
            self.total_tokens += added_total
        else:
            self.total_tokens += max(0, int(other.prompt_tokens or 0)) + max(
                0, int(other.completion_tokens or 0)
            )

    def to_dict(self) -> dict[str, int]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
        }


@dataclass
class StreamChunk:
    """对 OpenAI ``chat.completions`` 流式分片做的统一抽象，便于测试替换。"""

    content: str | None = None
    tool_call_deltas: list[ToolCallDelta] = field(default_factory=list)
    finish_reason: str | None = None
    usage: TokenUsage | None = None


class LLMBackend:
    """LLM 后端接口：返回一个异步迭代器，逐块产出 :class:`StreamChunk`。"""

    def open_stream(self, messages: list[dict], tools: list[dict] | None = None) -> AsyncIterator[StreamChunk]:
        raise NotImplementedError


def _describe(exc: Exception) -> str:
    return f"{type(exc).__name__}: {exc}"


def _parse_usage(raw_usage: Any) -> TokenUsage | None:
    if raw_usage is None:
        return None
    if isinstance(raw_usage, dict):
        p = int(raw_usage.get("prompt_tokens") or 0)
        c = int(raw_usage.get("completion_tokens") or 0)
        t = int(raw_usage.get("total_tokens") or 0)
    else:
        p = int(getattr(raw_usage, "prompt_tokens", 0) or 0)
        c = int(getattr(raw_usage, "completion_tokens", 0) or 0)
        t = int(getattr(raw_usage, "total_tokens", 0) or 0)
    if p == 0 and c == 0 and t == 0:
        return None
    return TokenUsage(prompt_tokens=p, completion_tokens=c, total_tokens=t or (p + c))


def _convert_chunk(raw: Any) -> StreamChunk:
    # OpenAI / DeepSeek 流式 usage 在尾帧产出，此时 choices 往往为空列表，必须先解析 usage
    usage = _parse_usage(getattr(raw, "usage", None))
    choices = getattr(raw, "choices", None) or []
    if not choices:
        return StreamChunk(usage=usage)
    choice = choices[0]
    delta = getattr(choice, "delta", None)
    content = getattr(delta, "content", None) if delta is not None else None
    deltas: list[ToolCallDelta] = []
    raw_tool_calls = getattr(delta, "tool_calls", None) if delta is not None else None
    for raw_call in raw_tool_calls or []:
        function = getattr(raw_call, "function", None)
        deltas.append(
            ToolCallDelta(
                index=int(getattr(raw_call, "index", 0) or 0),
                id=getattr(raw_call, "id", None),
                name=getattr(function, "name", None) if function is not None else None,
                arguments=getattr(function, "arguments", None) if function is not None else None,
            )
        )
    return StreamChunk(
        content=content,
        tool_call_deltas=deltas,
        finish_reason=getattr(choice, "finish_reason", None),
        usage=usage,
    )


class UnavailableBackend(LLMBackend):
    """真实模式但客户端不可用（例如缺少 API Key / openai 包缺失）时使用：

    一进入流式调用就抛 ``LLMError``，由 Agent 层统一走 50302 规则降级。
    """

    def __init__(self, reason: str) -> None:
        self.reason = reason

    async def open_stream(
        self, messages: list[dict], tools: list[dict] | None = None
    ) -> AsyncIterator[StreamChunk]:
        raise LLMError(self.reason)
        yield StreamChunk()  # pragma: no cover - 让函数成为异步生成器


class OpenAIBackend(LLMBackend):
    """真实 LLM 后端：DeepSeek / 通义千问 / 华为云 ModelArts MaaS 等 OpenAI 兼容端点。"""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        timeout_seconds: float | None = None,
        max_tokens: int | None = None,
    ) -> None:
        from openai import AsyncOpenAI  # 延迟导入：Mock 模式下不依赖 openai 运行

        self.settings = settings
        self.base_url = (base_url if base_url is not None else (settings.llm_base_url if settings else "")).rstrip("/")
        self.api_key = api_key if api_key is not None else (settings.llm_api_key if settings else "")
        self.model = model if model is not None else (settings.llm_model if settings else "")
        self.timeout_seconds = (
            float(timeout_seconds)
            if timeout_seconds is not None
            else (settings.llm_timeout_seconds if settings else 25.0)
        )
        self.max_tokens = (
            int(max_tokens)
            if max_tokens is not None
            else (settings.llm_max_tokens if settings else 2048)
        )
        self._client = AsyncOpenAI(
            base_url=self.base_url,
            api_key=self.api_key or "sk-not-configured",
            timeout=self.timeout_seconds,
            max_retries=0,
        )

    async def open_stream(
        self, messages: list[dict], tools: list[dict] | None = None
    ) -> AsyncIterator[StreamChunk]:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            "stream_options": {"include_usage": True},
            "temperature": 0.2,
        }
        if self.max_tokens > 0:
            kwargs["max_tokens"] = self.max_tokens
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"

        try:
            stream = await self._client.chat.completions.create(**kwargs)
        except Exception as exc:  # 超时 / 鉴权 / 限流 / 网络错误
            raise LLMError(_describe(exc)) from exc

        try:
            async for raw in stream:
                yield _convert_chunk(raw)
        except Exception as exc:
            raise LLMError(_describe(exc)) from exc
        finally:
            close = getattr(stream, "close", None)
            if callable(close):
                try:
                    await close()
                except Exception:  # pragma: no cover - 关闭失败忽略
                    pass

    async def close(self) -> None:
        try:
            await self._client.close()
        except Exception:  # pragma: no cover
            pass
