"""诊断服务编排层：错误映射、缓存 Key 计算、Agent 构造。"""

from __future__ import annotations

import hashlib
from typing import Any

from .agent import BaseAgent, build_agent
from .cache import CacheBackend
from .clients import DownstreamError, JudgeClient, ProblemClient, SubmissionNotFound
from .config import AI_CACHE_PREFIX, TERMINAL_STATUSES, Settings
from .envelope import CODE_INTERNAL_ERROR, CODE_NOT_FOUND, ApiError
from .llm import LLMBackend
from .tools import ToolExecutor


def compute_cache_key(detail: dict, user_question: str | None) -> str:
    """契约冻结公式：

    ``sha256(f"{problem_id}:{language}:{status}:{code.strip()}:{(user_question or '').strip()}")``
    """
    raw = (
        f"{detail.get('problem_id')}:"
        f"{detail.get('language')}:"
        f"{detail.get('status')}:"
        f"{(detail.get('code') or '').strip()}:"
        f"{(user_question or '').strip()}"
    )
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return AI_CACHE_PREFIX + digest


def is_terminal_status(detail: dict) -> bool:
    """只有终态（AC/WA/TLE/RE/CE/SE）才允许读/写诊断缓存。"""
    return str(detail.get("status") or "").upper() in TERMINAL_STATUSES


class DiagnoseService:
    """把下游客户端、缓存与 Agent 组装成一个可用的诊断服务。"""

    def __init__(
        self,
        settings: Settings,
        problem_client: ProblemClient,
        judge_client: JudgeClient,
        cache: CacheBackend,
        llm_backend: LLMBackend | None = None,
    ) -> None:
        self.settings = settings
        self.problem_client = problem_client
        self.judge_client = judge_client
        self.cache = cache
        self.llm_backend = llm_backend

    async def fetch_detail(self, submission_id: int, request_id: str = "") -> dict:
        """拉取提交上下文；把下游异常转换成契约错误码。"""
        try:
            detail = await self.problem_client.get_submission_detail(submission_id, request_id)
        except SubmissionNotFound as exc:
            raise ApiError(404, CODE_NOT_FOUND, "提交记录不存在") from exc
        except DownstreamError as exc:
            # 下游不可用不是用户的错：按统一内部错误 50001 返回。
            raise ApiError(500, CODE_INTERNAL_ERROR, f"获取提交上下文失败：{exc}") from exc
        if not isinstance(detail, dict):
            raise ApiError(500, CODE_INTERNAL_ERROR, "获取提交上下文失败：响应结构异常")
        if detail.get("id") is None:
            # 兜底：契约要求 data.id 存在；缺失时用请求的 ID 补齐，保证归属校验与工具锁可用
            detail = {**detail, "id": int(submission_id)}
        return detail

    def make_executor(self, detail: dict, request_id: str) -> ToolExecutor:
        return ToolExecutor(self.settings, detail, self.judge_client, request_id)

    def make_agent(
        self, detail: dict, user_question: str, executor: ToolExecutor
    ) -> BaseAgent:
        return build_agent(
            settings=self.settings,
            detail=detail,
            user_question=user_question,
            executor=executor,
            backend=self.llm_backend,
        )

    # —— 缓存读写（fail-open，Redis 故障不影响诊断）——
    async def cache_get(self, key: str) -> dict[str, Any] | None:
        if not self.settings.ai_cache_enabled:
            return None
        value = await self.cache.get_json(key)
        return value if isinstance(value, dict) else None

    async def cache_put(self, key: str, payload: dict, ttl: int) -> None:
        if not self.settings.ai_cache_enabled:
            return
        await self.cache.set_json(key, payload, ttl)
