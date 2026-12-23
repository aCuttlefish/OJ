"""可观测性：Prometheus 指标 + 统一 request_id / 访问日志中间件。

契约要求（docs/03 第 9 节）：
- ``http_requests_total{method, path, status}``
- ``http_request_duration_seconds{method, path}``
- ``oj_judge_tasks_total{status="..."}``
其中 HTTP 指标的 ``path`` 必须使用路由模板（如 ``/internal/v1/judge/dry-run``），
禁止使用带真实 ID 的原始路径，否则 Prometheus 时间序列基数会爆炸。
"""

from __future__ import annotations

import logging
import time

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

from .envelope import new_request_id, request_id_var

logger = logging.getLogger("judge_worker")

# —— 基础 HTTP 指标（契约强制）——
HTTP_REQUESTS_TOTAL = Counter(
    "http_requests_total",
    "Total number of HTTP requests handled by judge-worker",
    ["method", "path", "status"],
)
HTTP_REQUEST_DURATION = Histogram(
    "http_request_duration_seconds",
    "HTTP request duration in seconds",
    ["method", "path"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0),
)

# —— 判题业务指标（任务书要求）——
JUDGE_TASKS_TOTAL = Counter(
    "oj_judge_tasks_total",
    "Number of sandbox judge tasks by final verdict (MQ judge tasks and dry-run requests)",
    ["status"],
)


class ObservabilityMiddleware:
    """纯 ASGI 中间件：写入 request_id 上下文、统计 HTTP 指标、回写 X-Request-Id。"""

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
        # 网关/调用方会传 X-Request-Id；直连时自己生成，保证链路追踪不断裂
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
