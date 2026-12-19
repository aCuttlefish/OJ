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
class StreamChunk:
    """对 OpenAI ``chat.completions`` 流式分片做的统一抽象，便于测试替换。"""

    content: str | None = None
    tool_call_deltas: list[ToolCallDelta] = field(default_factory=list)
    finish_reason: str | None = None


class LLMBackend:
    """LLM 后端接口：返回一个异步迭代器，逐块产出 :class:`StreamChunk`。"""

    def open_stream(self, messages: list[dict], tools: list[dict] | None = None) -> AsyncIterator[StreamChunk]:
        raise NotImplementedError


def _describe(exc: Exception) -> str:
    return f"{type(exc).__name__}: {exc}"


def _convert_chunk(raw: Any) -> StreamChunk:
    choices = getattr(raw, "choices", None) or []
    if not choices:
        return StreamChunk()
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

    def __init__(self, settings: Settings) -> None:
        from openai import AsyncOpenAI  # 延迟导入：Mock 模式下不依赖 openai 运行

        self.settings = settings
        self._client = AsyncOpenAI(
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key or "sk-not-configured",
            timeout=settings.llm_timeout_seconds,
            max_retries=0,
        )

    async def open_stream(
        self, messages: list[dict], tools: list[dict] | None = None
    ) -> AsyncIterator[StreamChunk]:
        kwargs: dict[str, Any] = {
            "model": self.settings.llm_model,
            "messages": messages,
            "stream": True,
            "temperature": 0.2,
        }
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
