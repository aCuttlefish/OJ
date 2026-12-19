"""下游服务 HTTP 客户端。

- ``ProblemClient``：调 problem-submission ``GET /internal/v1/submissions/{id}/detail``（超时 5s）。
- ``JudgeClient``：调 judge-worker ``POST /internal/v1/judge/dry-run``（超时 20s，预留 g++ 编译与排队时间）。

两者都携带 ``X-Internal-Token``，并透传 ``X-Request-Id`` 用作链路追踪。
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from .config import JUDGE_TIMEOUT_SECONDS, PROBLEM_TIMEOUT_SECONDS, Settings
from .resolver import ServiceResolver, ServiceUnavailable

logger = logging.getLogger("ai_agent.clients")


class DownstreamError(RuntimeError):
    """下游服务调用失败（网络、HTTP 或业务码异常）。"""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class SubmissionNotFound(DownstreamError):
    """提交记录不存在。"""


class _BaseClient:
    def __init__(
        self,
        settings: Settings,
        resolver: ServiceResolver,
        timeout: float,
        transport: httpx.AsyncBaseTransport | None = None,
        service: str = "",
    ) -> None:
        self.settings = settings
        self.resolver = resolver
        self.service = service
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=3.0),
            transport=transport,
        )

    def _headers(self, request_id: str | None) -> dict[str, str]:
        headers = {
            "X-Internal-Token": self.settings.internal_api_token,
            "Content-Type": "application/json",
        }
        if request_id:
            headers["X-Request-Id"] = request_id
        return headers

    async def _base_url(self) -> str:
        try:
            return await self.resolver.base_url(self.service)
        except ServiceUnavailable as exc:
            raise DownstreamError(f"服务发现失败：{self.service} 无可用实例") from exc

    async def close(self) -> None:
        await self._client.aclose()


class ProblemClient(_BaseClient):
    """problem-submission 内部接口客户端。"""

    def __init__(
        self,
        settings: Settings,
        resolver: ServiceResolver,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(
            settings,
            resolver,
            timeout=PROBLEM_TIMEOUT_SECONDS,
            transport=transport,
            service="problem-submission",
        )

    async def get_submission_detail(self, submission_id: int, request_id: str | None = None) -> dict:
        base = await self._base_url()
        url = f"{base}/internal/v1/submissions/{int(submission_id)}/detail"
        try:
            response = await self._client.get(url, headers=self._headers(request_id))
        except httpx.HTTPError as exc:
            raise DownstreamError(f"problem-submission 不可达：{exc}") from exc

        if response.status_code == 404:
            raise SubmissionNotFound("提交记录不存在", status_code=404)
        if response.status_code == 403:
            raise DownstreamError("problem-submission 拒绝了内部令牌（403）", status_code=403)
        if response.status_code != 200:
            raise DownstreamError(
                f"problem-submission 返回 HTTP {response.status_code}", status_code=response.status_code
            )
        try:
            body = response.json()
        except ValueError as exc:
            raise DownstreamError("problem-submission 返回了非 JSON 响应") from exc
        if not isinstance(body, dict):
            raise DownstreamError("problem-submission 响应结构异常")
        code = body.get("code")
        if code == 40401:
            raise SubmissionNotFound("提交记录不存在", status_code=404)
        if code != 0:
            raise DownstreamError(
                f"problem-submission 业务错误 code={code} message={body.get('message')}"
            )
        data = body.get("data")
        if not isinstance(data, dict):
            raise DownstreamError("problem-submission 返回的 data 不是对象")
        return data


class JudgeClient(_BaseClient):
    """judge-worker 沙箱试运行客户端。"""

    def __init__(
        self,
        settings: Settings,
        resolver: ServiceResolver,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(
            settings,
            resolver,
            timeout=JUDGE_TIMEOUT_SECONDS,
            transport=transport,
            service="judge-worker",
        )

    async def dry_run(
        self,
        *,
        language: str,
        code: str,
        stdin: str = "",
        expected_output: str | None = None,
        time_limit_ms: int | None = None,
        memory_limit_mb: int | None = None,
        request_id: str | None = None,
    ) -> dict:
        """调用沙箱试运行接口。

        特别注意：``expected_output`` 为空（None 或空字符串）时**不传该字段**，
        避免把空字符串误当成“期望输出”参与比对（契约：空值即跳过输出比对）。
        """
        base = await self._base_url()
        url = f"{base}/internal/v1/judge/dry-run"
        payload: dict[str, Any] = {
            "language": language,
            "code": code,
            "stdin": stdin or "",
        }
        if expected_output:
            payload["expected_output"] = expected_output
        if time_limit_ms is not None:
            payload["time_limit_ms"] = int(time_limit_ms)
        if memory_limit_mb is not None:
            payload["memory_limit_mb"] = int(memory_limit_mb)

        try:
            response = await self._client.post(
                url, headers=self._headers(request_id), json=payload
            )
        except httpx.HTTPError as exc:
            raise DownstreamError(f"judge-worker 不可达：{exc}") from exc

        if response.status_code != 200:
            raise DownstreamError(
                f"judge-worker 返回 HTTP {response.status_code}", status_code=response.status_code
            )
        try:
            body = response.json()
        except ValueError as exc:
            raise DownstreamError("judge-worker 返回了非 JSON 响应") from exc
        if not isinstance(body, dict):
            raise DownstreamError("judge-worker 响应结构异常")
        code = body.get("code")
        if code != 0:
            raise DownstreamError(
                f"judge-worker 业务错误 code={code} message={body.get('message')}"
            )
        data = body.get("data")
        if not isinstance(data, dict):
            raise DownstreamError("judge-worker 返回的 data 不是对象")
        return data
