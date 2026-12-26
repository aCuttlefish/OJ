"""可观测性：Prometheus 指标 + 统一 request_id / 访问日志中间件。

契约要求（docs/03 第 9 节）：
- ``http_requests_total{method, path, status}``
- ``http_request_duration_seconds{method, path}``
其中 ``path`` 必须使用路由模板（如 ``/api/v1/ai/diagnose``），禁止使用带真实 ID 的原始路径，
否则 Prometheus 时间序列基数会爆炸。
"""

from __future__ import annotations

import logging
import time

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

from .envelope import new_request_id, request_id_var

logger = logging.getLogger("ai_agent")

# —— 基础 HTTP 指标（契约强制）——
HTTP_REQUESTS_TOTAL = Counter(
    "http_requests_total",
    "Total number of HTTP requests handled by ai-agent",
    ["method", "path", "status"],
)
HTTP_REQUEST_DURATION = Histogram(
    "http_request_duration_seconds",
    "HTTP request duration in seconds",
    ["method", "path"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0),
)

# —— AI Agent 业务指标（任务书要求：诊断请求量、缓存命中数、LLM 延迟、降级次数）——
AI_DIAGNOSE_REQUESTS_TOTAL = Counter(
    "ai_diagnose_requests_total",
    "Number of AI diagnose requests",
    ["stream"],
)
AI_CACHE_HITS_TOTAL = Counter(
    "ai_cache_hits_total",
    "Number of diagnose results served from Redis cache",
    ["stream"],
)
AI_CACHE_MISSES_TOTAL = Counter(
    "ai_cache_misses_total",
    "Number of diagnose requests that missed the cache",
)
AI_LLM_REQUEST_DURATION = Histogram(
    "ai_llm_request_duration_seconds",
    "Duration of a single LLM streaming round",
    buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 20.0, 30.0, 60.0),
)
AI_LLM_DEGRADED_TOTAL = Counter(
    "ai_llm_degraded_total",
    "Number of LLM calls that timed out / failed and fell back to rule-based analysis",
)
AI_TOOL_CALLS_TOTAL = Counter(
    "ai_tool_calls_total",
    "Number of Function Calling tool executions",
    ["tool", "status"],
)
AI_LLM_TOKENS_TOTAL = Counter(
    "ai_llm_tokens_total",
    "Total LLM tokens consumed by ai-agent",
    ["type"],
)


class ObservabilityMiddleware:
    """纯 ASGI 中间件：写入 request_id 上下文、统计 HTTP 指标、回写 X-Request-Id。

    使用纯 ASGI 实现（而非 ``BaseHTTPMiddleware``），避免包装层破坏 SSE 流式输出的实时性。
    """

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in scope.get("headers", [])
        }
        # 网关会注入 X-Request-Id；直连（本地调试）时自己生成，保证链路追踪不断裂
        request_id = headers.get("x-request-id") or new_request_id()
        scope.setdefault("state", {})["request_id"] = request_id

        token = request_id_var.set(request_id)
        method = scope.get("method", "GET")
        started = time.perf_counter()
        status_holder = {"status": "500"}

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status_holder["status"] = str(message["status"])
                raw_headers = list(message.get("headers") or [])
                if not any(k.lower() == b"x-request-id" for k, _ in raw_headers):
                    raw_headers.append((b"x-request-id", request_id.encode("latin-1", "replace")))
                message["headers"] = raw_headers
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            duration = time.perf_counter() - started
            route = scope.get("route")
            # 路由模板作为 path 标签，避免高基数
            path = getattr(route, "path", None) or "<unmatched>"
            HTTP_REQUESTS_TOTAL.labels(
                method=method, path=path, status=status_holder["status"]
            ).inc()
            HTTP_REQUEST_DURATION.labels(method=method, path=path).observe(duration)
            logger.info(
                "http_request method=%s path=%s status=%s duration_ms=%.1f request_id=%s",
                method,
                path,
                status_holder["status"],
                duration * 1000,
                request_id,
            )
            request_id_var.reset(token)


def metrics_payload() -> tuple[bytes, str]:
    """返回 Prometheus 文本格式的指标与 Content-Type。"""
    return generate_latest(), CONTENT_TYPE_LATEST
