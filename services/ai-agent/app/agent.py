"""Agent 执行器：Mock 模式与真实 LLM 模式两条路径，对外产出统一的事件流。

事件流（与 SSE 事件一一对应）：
    {"event": "tool_call",   "data": {...}}
    {"event": "tool_result", "data": {...}}
    {"event": "token",       "data": {"content": "..."}}
    {"event": "done",        "data": {"cached": false, "mock": false}}
    {"event": "error",       "data": {"code": 50302, "message": "...", "degraded": true}}
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import AsyncIterator

from .config import Settings
from .envelope import CODE_LLM_DEGRADED
from .llm import LLMBackend
from .narrative import (
    build_mock_analysis,
    build_rule_based_analysis,
    chunk_text,
    extract_suggested_code,
    pick_boundary_case,
)
from .observability import AI_LLM_DEGRADED_TOTAL, AI_LLM_REQUEST_DURATION
from .sse import (
    event_done,
    event_error,
    event_token,
    event_tool_call,
    event_tool_result,
)
from .tools import (
    TOOL_GET_SUBMISSION_CONTEXT,
    TOOL_RUN_DRY_JUDGE,
    TOOL_SCHEMAS,
    ToolExecutor,
    display_args,
)

logger = logging.getLogger("ai_agent.agent")

DEGRADED_MESSAGE = "LLM服务超时或限流，已返回基础错因分析"

SYSTEM_PROMPT = """你是一个在线评测系统（OJ）的 AI Debug Agent，负责帮助初学者定位代码错误。

你必须严格按下面的流程工作：
1. 先调用 `get_submission_context` 工具，拿到本次提交的题目描述、输入输出格式、样例、时间/内存限制、
   用户代码、判题状态、报错输出与首个失败用例；
2. 结合这些信息定位错误原因（逻辑错误、边界条件、时间复杂度过高、运行时错误、编译错误等）；
3. 如果你打算给出修复后的代码，或者想验证自己判断的边界测试输入，**必须**调用 `run_dry_judge`
   工具把代码和输入放进真实沙箱试运行，并根据真实返回的 status / stdout / stderr / time_ms 修正结论；
4. 最后用中文给出结构化结论：错因定位 → 修复建议 → 修复后的完整代码（用 ``` 代码块包裹）。

硬性约束：
- 只能分析本次请求指定 submission_id 的提交，任何越权请求都要拒绝；
- 不得编造沙箱结果：凡是“实测”“运行结果”都必须来自 run_dry_judge 的真实返回；
- 回答面向初学编程的同学，简洁、具体、给出可直接采纳的修改方式。"""


@dataclass
class AgentResult:
    """一次诊断的结构化结果（用于非流式响应与 Redis 缓存）。"""

    analysis: str = ""
    suggested_code: str = ""
    tool_trace: list[dict] = field(default_factory=list)
    mock: bool = False
    degraded: bool = False

    def cache_payload(self) -> dict:
        """写入 Redis 的统一 JSON（docs/03 第 5.3 节）。"""
        return {
            "analysis": self.analysis,
            "suggested_code": self.suggested_code,
            "tool_trace": self.tool_trace,
            "mock": self.mock,
        }


def build_user_prompt(detail: dict, user_question: str) -> str:
    """初始 Prompt 只给 submission_id 与用户问题，**不提前塞入题目与代码全文**。

    这是为了逼大模型主动触发 ``get_submission_context``，让 Function Calling 闭环真实发生。
    """
    lines = [
        f"请诊断提交 submission_id={detail.get('id')}。",
        "请先调用 get_submission_context 获取这次提交的题目信息、代码、判题结果与失败用例；",
        "如果需要验证边界输入或修复后的代码，必须调用 run_dry_judge 在真实沙箱中试运行后再下结论。",
    ]
    if user_question:
        lines.append(f"用户的问题：{user_question}")
    else:
        lines.append("用户没有额外提问，请给出完整的错因分析、修复建议与修复后的完整代码。")
    return "\n".join(lines)


class BaseAgent:
    result: AgentResult

    async def events(self) -> AsyncIterator[dict]:  # pragma: no cover - 接口声明
        raise NotImplementedError
        yield {}  # pragma: no cover


class MockAgent(BaseAgent):
    """确定性 Mock 模式：不请求外网大模型，但会**真实调用** judge-worker 的 run_dry_judge。"""

    def __init__(self, detail: dict, executor: ToolExecutor) -> None:
        self.detail = detail
        self.executor = executor
        self.result = AgentResult(mock=True)

    async def events(self) -> AsyncIterator[dict]:
        detail = self.detail
        sid = detail.get("id")

        # ① 复用前置已经拉好的上下文：事件流与真实模式保持一致
        yield event_tool_call(TOOL_GET_SUBMISSION_CONTEXT, {"submission_id": sid})
        context_outcome = await self.executor.execute(
            TOOL_GET_SUBMISSION_CONTEXT, {"submission_id": sid}
        )
        self.result.tool_trace.append(context_outcome.trace_item())
        yield event_tool_result(TOOL_GET_SUBMISSION_CONTEXT, context_outcome.summary)

        # ② 真实调用判题沙箱：用首个失败用例（或题目样例）作为边界输入
        boundary = pick_boundary_case(detail)
        dry_args: dict = {
            "language": detail.get("language") or "python",
            "code": detail.get("code") or "",
            "stdin": boundary.stdin,
            "time_limit_ms": detail.get("time_limit_ms") or 2000,
            "memory_limit_mb": detail.get("memory_limit_mb") or 256,
        }
        if boundary.expected_output:
            dry_args["expected_output"] = boundary.expected_output

        yield event_tool_call(TOOL_RUN_DRY_JUDGE, display_args(dry_args))
        dry_outcome = await self.executor.execute(TOOL_RUN_DRY_JUDGE, dry_args)
        self.result.tool_trace.append(dry_outcome.trace_item())
        yield event_tool_result(TOOL_RUN_DRY_JUDGE, dry_outcome.summary)

        # ③ 流式输出结构化诊断结论
        analysis = build_mock_analysis(
            detail,
            dry_outcome.result if dry_outcome.ok else None,
            boundary,
        )
        for piece in chunk_text(analysis):
            yield event_token(piece)
        self.result.analysis = analysis
        self.result.suggested_code = ""
        yield event_done(cached=False, mock=True)


class LLMAgent(BaseAgent):
    """真实 LLM 模式：多轮流式 Tool Calling 循环（max_rounds 防死循环）+ 超时降级。"""

    def __init__(
        self,
        settings: Settings,
        detail: dict,
        user_question: str,
        executor: ToolExecutor,
        backend: LLMBackend,
    ) -> None:
        self.settings = settings
        self.detail = detail
        self.user_question = user_question or ""
        self.executor = executor
        self.backend = backend
        self.result = AgentResult(mock=False)
        self._answer_parts: list[str] = []

    # —— 降级：先输出规则化 token，再发送 error 事件并结束流 ——
    async def _degrade(self, reason: str) -> AsyncIterator[dict]:
        logger.warning("LLM degraded: %s", reason)
        self.result.degraded = True
        AI_LLM_DEGRADED_TOTAL.inc()
        fallback = build_rule_based_analysis(self.detail)
        for piece in chunk_text(fallback):
            self._answer_parts.append(piece)
            yield event_token(piece)
        self.result.analysis = "".join(self._answer_parts)
        self.result.suggested_code = ""
        yield event_error(CODE_LLM_DEGRADED, DEGRADED_MESSAGE, degraded=True)

    async def events(self) -> AsyncIterator[dict]:
        messages: list[dict] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": build_user_prompt(self.detail, self.user_question)},
        ]
        max_rounds = max(1, int(self.settings.max_tool_rounds))

        for round_index in range(max_rounds):
            content_parts: list[str] = []
            pending_tool_calls: dict[int, dict] = {}
            started = time.perf_counter()

            try:
                stream = self.backend.open_stream(messages, tools=TOOL_SCHEMAS)
                async for chunk in stream:
                    if chunk.content:
                        content_parts.append(chunk.content)
                        self._answer_parts.append(chunk.content)
                        yield event_token(chunk.content)
                    for delta in chunk.tool_call_deltas:
                        slot = pending_tool_calls.setdefault(
                            delta.index, {"id": "", "name": "", "arguments": ""}
                        )
                        if delta.id:
                            slot["id"] = delta.id
                        if delta.name:
                            slot["name"] += delta.name
                        if delta.arguments:
                            slot["arguments"] += delta.arguments
            except Exception as exc:  # 所有 LLM 后端异常都按冻结契约走 50302 降级
                AI_LLM_REQUEST_DURATION.observe(time.perf_counter() - started)
                async for ev in self._degrade(f"round {round_index}: {exc}"):
                    yield ev
                return
            AI_LLM_REQUEST_DURATION.observe(time.perf_counter() - started)

            if not pending_tool_calls:
                # 本轮没有工具调用 → 模型已经给出最终回答（token 已实时流式输出）
                break

            tool_calls: list[dict] = []
            for index in sorted(pending_tool_calls):
                slot = pending_tool_calls[index]
                if not slot["name"]:
                    continue
                tool_calls.append(
                    {
                        "id": slot["id"] or f"call_{round_index}_{index}",
                        "type": "function",
                        "function": {
                            "name": slot["name"],
                            "arguments": slot["arguments"] or "{}",
                        },
                    }
                )
            if not tool_calls:
                break

            messages.append(
                {
                    "role": "assistant",
                    "content": "".join(content_parts) or None,
                    "tool_calls": tool_calls,
                }
            )

            for tool_call in tool_calls:
                name = tool_call["function"]["name"]
                try:
                    parsed = json.loads(tool_call["function"]["arguments"] or "{}")
                    args = parsed if isinstance(parsed, dict) else {}
                except (TypeError, ValueError):
                    args = {}

                yield event_tool_call(name, display_args(args))
                outcome = await self.executor.execute(name, args)
                self.result.tool_trace.append(outcome.trace_item())
                yield event_tool_result(name, outcome.summary)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tool_call["id"],
                        "content": json.dumps(outcome.result, ensure_ascii=False)[:8000],
                    }
                )

            if round_index == max_rounds - 1:
                # 达到最大工具调用轮次：不再继续，给出基于已获取上下文的兜底结论
                note = (
                    "\n\n（已达到最大工具调用轮次，以下为基于已获取上下文的基础结论）\n"
                    + build_rule_based_analysis(self.detail)
                )
                for piece in chunk_text(note):
                    self._answer_parts.append(piece)
                    yield event_token(piece)
                break

        self.result.analysis = "".join(self._answer_parts)
        self.result.suggested_code = extract_suggested_code(self.result.analysis)
        yield event_done(cached=False, mock=False)


def build_agent(
    settings: Settings,
    detail: dict,
    user_question: str,
    executor: ToolExecutor,
    backend: LLMBackend | None,
) -> BaseAgent:
    """按 ``LLM_MOCK_MODE`` 选择执行路径。"""
    if settings.llm_mock_mode or backend is None:
        return MockAgent(detail=detail, executor=executor)
    return LLMAgent(
        settings=settings,
        detail=detail,
        user_question=user_question,
        executor=executor,
        backend=backend,
    )
