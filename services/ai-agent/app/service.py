"""诊断服务编排层：错误映射、缓存 Key 计算、Agent 构造。"""

from __future__ import annotations

import asyncio
import hashlib
from typing import Any

from .agent import BaseAgent, build_agent
from .cache import CacheBackend
from .clients import DownstreamError, JudgeClient, ProblemClient, SubmissionNotFound
from .config import AI_CACHE_PREFIX, TERMINAL_STATUSES, Settings
from .envelope import CODE_INTERNAL_ERROR, CODE_NOT_FOUND, ApiError
from .llm import LLMBackend
from .tools import ToolExecutor


def _failure_signature(detail: dict) -> tuple[str, str]:
    failed = detail.get("failed_case")
    if isinstance(failed, dict):
        fail_sig = (
            f"{failed.get('case_index', '')}:"
            f"{failed.get('input', '')}:"
            f"{failed.get('expected', '')}:"
            f"{failed.get('actual', '')}"
        )
    else:
        fail_sig = ""
    err_sig = (detail.get("error_output") or "").strip()
    return fail_sig, err_sig


def compute_cache_key(
    detail: dict,
    user_question: str | None,
    *,
    mode: str = "",
    model: str = "",
    diagnose_mode: str = "fix",
) -> str:
    """诊断缓存键：隔离 Mock/真实模型、诊断模式（fix/hint）、模型名及失败用例/报错输出。"""
    fail_sig, err_sig = _failure_signature(detail)
    raw = (
        f"{mode}:{diagnose_mode}:{model}:"
        f"{detail.get('problem_id')}:"
        f"{detail.get('language')}:"
        f"{detail.get('status')}:"
        f"{(detail.get('code') or '').strip()}:"
        f"{(user_question or '').strip()}:"
        f"{fail_sig}:{err_sig}"
    )
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return AI_CACHE_PREFIX + digest


def is_terminal_status(detail: dict) -> bool:
    """只有终态（AC/WA/TLE/MLE/RE/CE/SE）才允许读/写诊断缓存。"""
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
        self._inflight: dict[str, asyncio.Future[dict[str, Any] | None]] = {}

    def acquire_flight(self, cache_key: str) -> tuple[bool, asyncio.Future[dict[str, Any] | None]]:
        """同键并发请求合并（singleflight），避免未命中时重复调用付费 LLM。"""
        existing = self._inflight.get(cache_key)
        if existing is not None and not existing.done():
            return False, existing
        fut: asyncio.Future[dict[str, Any] | None] = asyncio.get_running_loop().create_future()
        self._inflight[cache_key] = fut
        return True, fut

    def finish_flight(
        self,
        cache_key: str,
        fut: asyncio.Future[dict[str, Any] | None],
        payload: dict[str, Any] | None,
    ) -> None:
        if self._inflight.get(cache_key) is fut:
            self._inflight.pop(cache_key, None)
        if not fut.done():
            fut.set_result(payload)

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

    def make_executor(
        self, detail: dict, request_id: str, *, mode: str = "fix"
    ) -> ToolExecutor:
        max_dry_runs = 1 if mode == "hint" else self.settings.max_dry_run_calls
        return ToolExecutor(
            self.settings,
            detail,
            self.judge_client,
            request_id,
            max_dry_run_calls=max_dry_runs,
        )

    def make_agent(
        self,
        detail: dict,
        user_question: str,
        executor: ToolExecutor,
        *,
        mode: str = "fix",
        history: list[dict] | None = None,
        mock_mode: bool | None = None,
        backend: LLMBackend | None = None,
        provider: str = "",
        model: str = "",
    ) -> BaseAgent:
        return build_agent(
            settings=self.settings,
            detail=detail,
            user_question=user_question,
            executor=executor,
            backend=backend if backend is not None else self.llm_backend,
            mode=mode,
            history=history,
            mock_mode=mock_mode,
            provider=provider,
            model=model,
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
