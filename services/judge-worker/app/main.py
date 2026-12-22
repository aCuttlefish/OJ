"""judge-worker 服务入口：FastAPI 应用、生命周期管理、路由注册。

双入口（同进程）：
- FastAPI 对外暴露 ``GET /health``、``GET /metrics`` 与内部试运行接口 ``POST /internal/v1/judge/dry-run``；
- 后台守护线程运行 RabbitMQ Consumer（prefetch=1 + Manual Ack）与 Nacos 注册心跳。

并发控制：MQ 消费线程与 dry-run 请求共用 ``threading.Semaphore(JUDGE_CONCURRENCY)``，
并且 dry-run 通过 ``asyncio.to_thread`` 把同步沙箱执行移出事件循环，严禁在协程里直接阻塞。
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import threading
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from .clients import ProblemClient, ProblemResolver
from .config import SERVICE_NAME, Settings
from .envelope import (
    CODE_BAD_REQUEST,
    CODE_FORBIDDEN,
    CODE_OK,
    ApiError,
    current_request_id,
    envelope,
)
from .errors import install_exception_handlers
from .nacos import NacosClient, NacosRegistry
from .observability import ObservabilityMiddleware, metrics_payload
from .sandbox.runner import DryRunResult, Sandbox
from .schemas import DryRunRequest
from .worker.consumer import RabbitMQConsumer
from .worker.processor import Processor

logger = logging.getLogger("judge_worker")


# --------------------------------------------------------------------------- #
# 运行时依赖容器
# --------------------------------------------------------------------------- #
class Runtime:
    """一次进程运行所需的全部依赖（便于测试时注入替身）。"""

    def __init__(
        self,
        settings: Settings,
        sandbox: Sandbox,
        problem_client,
        processor: Processor,
        consumer,
        nacos_registry: Optional[NacosRegistry],
    ) -> None:
        self.settings = settings
        self.sandbox = sandbox
        self.problem_client = problem_client
        self.processor = processor
        self.consumer = consumer
        self.nacos_registry = nacos_registry
        self._semaphore = threading.Semaphore(max(1, settings.judge_concurrency))

    def start(self) -> None:
        if self.nacos_registry is not None:
            self.nacos_registry.start()
        self.consumer.start()

    def shutdown(self) -> None:
        try:
            self.consumer.stop()
        finally:
            if self.nacos_registry is not None:
                self.nacos_registry.stop()
            close = getattr(self.problem_client, "close", None)
            if callable(close):
                close()

    def run_dry_run(
        self,
        language: str,
        code: str,
        stdin: str = "",
        expected_output: Optional[str] = None,
        time_limit_ms: Optional[int] = None,
        memory_limit_mb: Optional[int] = None,
    ) -> DryRunResult:
        """受 JUDGE_CONCURRENCY 信号量保护的沙箱试运行（在线程池中执行）。"""
        self._semaphore.acquire()
        try:
            return self.sandbox.run_single(
                language=language,
                code=code,
                stdin=stdin,
                expected_output=expected_output,
                time_limit_ms=time_limit_ms,
                memory_limit_mb=memory_limit_mb,
            )
        finally:
            self._semaphore.release()


def build_runtime(
    settings: Settings,
    *,
    consumer=None,
    problem_client=None,
    nacos_client: Optional[NacosClient] = None,
    sandbox: Optional[Sandbox] = None,
) -> Runtime:
    nacos_registry: Optional[NacosRegistry] = None
    resolver_nacos: Optional[NacosClient] = None
    if settings.use_nacos:
        nacos_client = nacos_client or NacosClient(settings)
        nacos_registry = NacosRegistry(settings, nacos_client)
        resolver_nacos = nacos_client

    resolver = ProblemResolver(settings, resolver_nacos)
    client = problem_client or ProblemClient(settings, resolver)
    sandbox_executor = sandbox or Sandbox(settings)
    processor = Processor(settings, client, sandbox_executor)
    if consumer is None:
        consumer = RabbitMQConsumer(settings, processor)
    return Runtime(
        settings=settings,
        sandbox=sandbox_executor,
        problem_client=client,
        processor=processor,
        consumer=consumer,
        nacos_registry=nacos_registry,
    )


def _check_internal_token(request: Request, settings: Settings) -> None:
    expected = (settings.internal_api_token or "").strip()
    provided = request.headers.get("X-Internal-Token", "")
    if not expected or not provided or not secrets.compare_digest(provided, expected):
        raise ApiError(403, CODE_FORBIDDEN, "内部令牌无效")


# --------------------------------------------------------------------------- #
# 应用工厂
# --------------------------------------------------------------------------- #
def create_app(
    settings: Optional[Settings] = None,
    *,
    consumer=None,
    problem_client=None,
    nacos_client: Optional[NacosClient] = None,
    sandbox: Optional[Sandbox] = None,
) -> FastAPI:
    """构造 FastAPI 应用；所有外部依赖都可注入替身，方便自动化测试。"""
    settings = settings or Settings.from_env()
    runtime = build_runtime(
        settings,
        consumer=consumer,
        problem_client=problem_client,
        nacos_client=nacos_client,
        sandbox=sandbox,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        logger.info("judge-worker 启动配置：%s", settings.loggable())
        runtime.start()
        try:
            yield
        finally:
            runtime.shutdown()

    app = FastAPI(
        title="OJ Elastic Judge Worker",
        description="在线代码评测系统弹性判题沙箱服务（FastAPI + RabbitMQ Consumer + Nacos）",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.state.runtime = runtime

    app.add_middleware(ObservabilityMiddleware)
    install_exception_handlers(app)

    # --------------------------- 观测端点 --------------------------- #
    @app.get("/health", include_in_schema=False)
    async def health() -> JSONResponse:
        """扁平 JSON 健康检查；RabbitMQ 断开时返回 HTTP 503 + down。"""
        rabbit_ok = bool(runtime.consumer.is_connected)
        dependencies = {"rabbitmq": "ok" if rabbit_ok else "down"}
        body = {
            "status": "ok" if rabbit_ok else "down",
            "service": settings.service_name,
            "dependencies": dependencies,
        }
        return JSONResponse(status_code=200 if rabbit_ok else 503, content=body)

    @app.get("/metrics", include_in_schema=False)
    async def metrics() -> Response:
        payload, content_type = metrics_payload()
        return Response(content=payload, headers={"Content-Type": content_type})

    # --------------------------- 内部试运行接口 --------------------------- #
    @app.post("/internal/v1/judge/dry-run")
    async def dry_run(payload: DryRunRequest, request: Request):
        _check_internal_token(request, settings)
        request_id = current_request_id(request.headers.get("X-Request-Id", ""))

        code = payload.code
        if not code.strip():
            raise ApiError(400, CODE_BAD_REQUEST, "code 不能为空")
        if len(code.encode("utf-8", "replace")) > settings.judge_max_code_bytes:
            raise ApiError(
                400,
                CODE_BAD_REQUEST,
                f"code 长度超过上限 {settings.judge_max_code_bytes} 字节",
            )

        time_limit_ms = (
            payload.time_limit_ms
            if payload.time_limit_ms is not None
            else settings.judge_default_time_ms
        )
        memory_limit_mb = (
            payload.memory_limit_mb
            if payload.memory_limit_mb is not None
            else settings.judge_default_memory_mb
        )

        # 严禁在事件循环中直接阻塞执行同步 subprocess：交给线程池并受信号量保护
        result: DryRunResult = await asyncio.to_thread(
            runtime.run_dry_run,
            payload.language,
            code,
            payload.stdin,
            payload.expected_output,
            time_limit_ms,
            memory_limit_mb,
        )
        # 契约：无论 AC/WA/TLE/RE/CE，均返回 HTTP 200 + code 0，实际结论在 data.status
        return JSONResponse(
            content=envelope(code=CODE_OK, message="ok", data=result.to_dict(), request_id=request_id)
        )

    return app


app = create_app()

__all__ = ["app", "create_app", "SERVICE_NAME"]
