"""ai-agent 服务入口：FastAPI 应用、生命周期管理、路由注册。"""

from __future__ import annotations

import asyncio
import logging
import re
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from .agent import AgentResult, BaseAgent
from .cache import CacheBackend, RedisCache
from .clients import JudgeClient, ProblemClient
from .config import AI_CACHE_TTL_SECONDS, SERVICE_NAME, Settings
from .envelope import (
    CODE_FORBIDDEN,
    CODE_LLM_DEGRADED,
    CODE_OK,
    CODE_UNAUTHORIZED,
    ApiError,
    current_request_id,
    envelope,
    json_error,
)
from .errors import install_exception_handlers
from .llm import LLMBackend
from .llm_config import LLMConfigManager
from .nacos import NacosClient, NacosRegistry
from .narrative import build_rule_based_analysis, chunk_text
from .observability import (
    AI_CACHE_HITS_TOTAL,
    AI_CACHE_MISSES_TOTAL,
    AI_DIAGNOSE_REQUESTS_TOTAL,
    ObservabilityMiddleware,
    metrics_payload,
)
from .resolver import ServiceResolver
from .schemas import DiagnoseRequest
from .service import DiagnoseService, compute_cache_key, is_terminal_status
from .sse import (
    EVENT_DONE,
    EVENT_ERROR,
    EVENT_TOKEN,
    SSE_CONTENT_TYPE,
    SSE_HEADERS,
    event_done,
    sse_event,
)

logger = logging.getLogger("ai_agent")

_POSITIVE_INT_RE = re.compile(r"^[0-9]+$")


# --------------------------------------------------------------------------- #
# 运行时依赖容器
# --------------------------------------------------------------------------- #
class Runtime:
    """一次进程运行所需的全部依赖（便于测试时注入替身）。"""

    def __init__(
        self,
        settings: Settings,
        resolver: ServiceResolver,
        problem_client: ProblemClient,
        judge_client: JudgeClient,
        cache: CacheBackend,
        llm_backend: LLMBackend | None,
        nacos_registry: NacosRegistry | None,
        service: DiagnoseService,
        llm_config: LLMConfigManager | None = None,
    ) -> None:
        self.settings = settings
        self.resolver = resolver
        self.problem_client = problem_client
        self.judge_client = judge_client
        self.cache = cache
        self.llm_backend = llm_backend
        self.nacos_registry = nacos_registry
        self.service = service
        self.llm_config = llm_config or LLMConfigManager(settings, injected_backend=llm_backend)

    async def start(self) -> None:
        if self.nacos_registry is not None:
            await self.nacos_registry.start()
        await self.llm_config.start()
        if not await self.cache.ping():
            logger.warning("Redis 不可达：诊断缓存自动降级为 fail-open（不影响主流程）")

    async def shutdown(self) -> None:
        await self.llm_config.stop()
        if self.nacos_registry is not None:
            await self.nacos_registry.stop()
        await self.problem_client.close()
        await self.judge_client.close()
        await self.cache.close()
        close = getattr(self.llm_backend, "close", None)
        if callable(close):
            await close()


def build_runtime(
    settings: Settings,
    *,
    problem_transport=None,
    judge_transport=None,
    cache: CacheBackend | None = None,
    llm_backend: LLMBackend | None = None,
    nacos_client: NacosClient | None = None,
) -> Runtime:
    nacos_registry: NacosRegistry | None = None
    active_nacos_client: NacosClient | None = nacos_client
    if settings.use_nacos:
        if active_nacos_client is None:
            active_nacos_client = NacosClient(settings)
        nacos_registry = NacosRegistry(settings, active_nacos_client)
    resolver = ServiceResolver(settings, nacos_registry)

    problem_client = ProblemClient(settings, resolver, transport=problem_transport)
    judge_client = JudgeClient(settings, resolver, transport=judge_transport)
    cache_backend: CacheBackend = cache or RedisCache(settings.redis_url)

    llm_config = LLMConfigManager(
        settings=settings,
        nacos_client=active_nacos_client,
        injected_backend=llm_backend,
    )

    service = DiagnoseService(
        settings=settings,
        problem_client=problem_client,
        judge_client=judge_client,
        cache=cache_backend,
        llm_backend=llm_backend,
    )
    return Runtime(
        settings=settings,
        resolver=resolver,
        problem_client=problem_client,
        judge_client=judge_client,
        cache=cache_backend,
        llm_backend=llm_backend,
        nacos_registry=nacos_registry,
        service=service,
        llm_config=llm_config,
    )


# --------------------------------------------------------------------------- #
# 工具函数
# --------------------------------------------------------------------------- #
def parse_user_id(raw: str | None) -> int | None:
    """校验 X-User-Id 为正整数；缺失或非法返回 None。"""
    if raw is None:
        return None
    value = raw.strip()
    if not _POSITIVE_INT_RE.match(value):
        return None
    parsed = int(value)
    return parsed if parsed > 0 else None


def _same_id(left, right) -> bool:
    try:
        return int(left) == int(right)
    except (TypeError, ValueError):
        return str(left) == str(right)


def _normalize_usage(raw_usage: object) -> dict[str, int]:
    if not isinstance(raw_usage, dict):
        return {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    return {
        "prompt_tokens": int(raw_usage.get("prompt_tokens") or 0),
        "completion_tokens": int(raw_usage.get("completion_tokens") or 0),
        "total_tokens": int(raw_usage.get("total_tokens") or 0),
    }


def _cache_data_for_response(cached: dict, *, cached_hit: bool) -> dict:
    return {
        "analysis": cached.get("analysis") or "",
        "suggested_code": cached.get("suggested_code") or "",
        "tool_trace": cached.get("tool_trace") or [],
        "cached": cached_hit,
        "mock": bool(cached.get("mock")),
        "degraded": False,
        "mode": cached.get("mode") or "fix",
        "usage": _normalize_usage(cached.get("usage")),
    }


async def _drain_agent(agent: BaseAgent) -> tuple[AgentResult, dict | None]:
    """非流式模式：把事件流消费完，只保留结构化结果。"""
    error_data: dict | None = None
    async for event in agent.events():
        if event["event"] == EVENT_ERROR:
            error_data = event["data"]
    return agent.result, error_data


async def _sse_from_cache(cached: dict, *, provider: str = "", model: str = ""):
    analysis = cached.get("analysis") or ""
    if analysis:
        yield sse_event(EVENT_TOKEN, {"content": analysis})
    is_mock = bool(cached.get("mock"))
    done = event_done(
        cached=True,
        mock=is_mock,
        mode=cached.get("mode") or "fix",
        usage=_normalize_usage(cached.get("usage")),
        provider="" if is_mock else provider,
        model="" if is_mock else model,
    )
    yield sse_event(done["event"], done["data"])


async def _sse_from_agent(
    agent: BaseAgent,
    runtime: Runtime,
    cache_key: str,
    terminal: bool,
    flight: asyncio.Future | None = None,
):
    """把 Agent 事件流编码成 SSE，并在正常结束时写回 Redis 缓存及唤醒同键等待者。"""
    payload_for_flight: dict | None = None
    gen = agent.events()
    try:
        async for event in gen:
            name = event["event"]
            if name == EVENT_DONE:
                # 先落缓存再发 done：避免客户端收到 done 后立刻断开导致缓存没写进去
                result = agent.result
                if terminal and not result.degraded and result.analysis:
                    payload = result.cache_payload()
                    await runtime.service.cache_put(
                        cache_key, payload, AI_CACHE_TTL_SECONDS
                    )
                    payload_for_flight = payload
            yield sse_event(name, event["data"])
            if name in (EVENT_ERROR, EVENT_DONE):
                # 降级协议：token（至少一条）→ error → 关闭流；正常则 done 后关闭
                return
    except Exception as exc:  # pragma: no cover - 流已开始，只能按降级协议收尾
        logger.exception("SSE 事件流异常中止 request_id=%s err=%s", current_request_id(), exc)
        yield sse_event(
            EVENT_ERROR,
            {"code": CODE_LLM_DEGRADED, "message": "诊断流异常中断，请稍后重试", "degraded": True},
        )
    finally:
        try:
            await gen.aclose()
        except Exception:  # pragma: no cover
            pass
        if flight is not None:
            runtime.service.finish_flight(cache_key, flight, payload_for_flight)


# --------------------------------------------------------------------------- #
# 应用工厂
# --------------------------------------------------------------------------- #
def create_app(
    settings: Settings | None = None,
    *,
    problem_transport=None,
    judge_transport=None,
    cache: CacheBackend | None = None,
    llm_backend: LLMBackend | None = None,
    nacos_client: NacosClient | None = None,
) -> FastAPI:
    """构造 FastAPI 应用；所有外部依赖都可注入替身，方便自动化测试。"""
    settings = settings or Settings.from_env()
    runtime = build_runtime(
        settings,
        problem_transport=problem_transport,
        judge_transport=judge_transport,
        cache=cache,
        llm_backend=llm_backend,
        nacos_client=nacos_client,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        logger.info("ai-agent 启动配置：%s", settings.loggable())
        await runtime.start()
        try:
            yield
        finally:
            await runtime.shutdown()

    app = FastAPI(
        title="OJ AI Debug Agent",
        description="在线代码评测系统 AI 诊断服务（Function Calling + SSE + 降级）",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.state.runtime = runtime

    app.add_middleware(ObservabilityMiddleware)
    install_exception_handlers(app)

    # --------------------------- 观测端点 --------------------------- #
    @app.get("/health", include_in_schema=False)
    async def health() -> JSONResponse:
        """扁平 JSON 健康检查；Redis 断开时返回 HTTP 200 + degraded。"""
        redis_ok = await runtime.cache.ping()
        dependencies: dict[str, str] = {"redis": "ok" if redis_ok else "down"}
        status = "ok" if redis_ok else "degraded"
        if runtime.nacos_registry is not None:
            nacos_ok = runtime.nacos_registry.registered
            dependencies["nacos"] = "ok" if nacos_ok else "down"
            if not nacos_ok:
                status = "degraded"
        body = {
            "status": status,
            "service": settings.service_name,
            "dependencies": dependencies,
        }
        return JSONResponse(status_code=200, content=body)

    @app.get("/metrics", include_in_schema=False)
    async def metrics() -> Response:
        payload, content_type = metrics_payload()
        return Response(content=payload, headers={"Content-Type": content_type})

    @app.get("/api/v1/ai/models")
    async def list_models(request: Request) -> JSONResponse:
        request_id = current_request_id(request.headers.get("X-Request-Id", ""))
        user_id = parse_user_id(request.headers.get("X-User-Id"))
        if user_id is None:
            raise ApiError(401, CODE_UNAUTHORIZED, "缺少或非法的用户身份（X-User-Id）")
        return JSONResponse(
            content=envelope(
                code=CODE_OK,
                message="ok",
                data=runtime.llm_config.public_models_payload(),
                request_id=request_id,
            )
        )

    # --------------------------- 核心诊断接口 --------------------------- #
    @app.post("/api/v1/ai/diagnose")
    async def diagnose(payload: DiagnoseRequest, request: Request):
        request_id = current_request_id(request.headers.get("X-Request-Id", ""))
        stream = bool(payload.stream)
        AI_DIAGNOSE_REQUESTS_TOTAL.labels(stream="true" if stream else "false").inc()

        # 1) 校验 X-User-Id 为正整数（缺失或非法 → 401 + 40101）
        user_id = parse_user_id(request.headers.get("X-User-Id"))
        if user_id is None:
            raise ApiError(401, CODE_UNAUTHORIZED, "缺少或非法的用户身份（X-User-Id）")
        user_role = (request.headers.get("X-User-Role") or "user").strip().lower()

        # 1.5) 解析动态模型配置（支持请求体指定 provider 或跟随 Nacos 默认配置）
        resolved_llm = runtime.llm_config.resolve(payload.provider)

        # 2) 在检查缓存与创建 StreamingResponse 之前，先拉提交上下文
        detail = await runtime.service.fetch_detail(payload.submission_id, request_id)

        # 3) 归属权校验：非本人且非管理员 → 403 + 40301
        if user_role != "admin" and not _same_id(detail.get("user_id"), user_id):
            raise ApiError(403, CODE_FORBIDDEN, "无权查看或诊断他人的提交")

        user_question = payload.user_question or ""
        diagnose_mode = payload.mode
        history_dicts = [turn.model_dump() for turn in payload.history]
        is_followup = len(history_dicts) > 0
        terminal = is_terminal_status(detail)
        cacheable = terminal and not is_followup
        runtime_mode = "mock" if resolved_llm.mock_mode else "llm"
        model_tag = "mock" if resolved_llm.mock_mode else resolved_llm.model
        cache_key = compute_cache_key(
            detail,
            user_question,
            mode=runtime_mode,
            model=model_tag,
            diagnose_mode=diagnose_mode,
        )

        def _hit_response(cached_payload: dict):
            AI_CACHE_HITS_TOTAL.labels(stream="true" if stream else "false").inc()
            is_mock = bool(cached_payload.get("mock"))
            if stream:
                return StreamingResponse(
                    _sse_from_cache(
                        cached_payload,
                        provider="" if is_mock else resolved_llm.provider_id,
                        model="" if is_mock else resolved_llm.model,
                    ),
                    media_type=SSE_CONTENT_TYPE,
                    headers=SSE_HEADERS,
                )
            hit_data = _cache_data_for_response(cached_payload, cached_hit=True)
            if not is_mock:
                hit_data["provider"] = resolved_llm.provider_id
                hit_data["model"] = resolved_llm.model
            return JSONResponse(
                content=envelope(
                    code=CODE_OK,
                    message="ok",
                    data=hit_data,
                    request_id=request_id,
                )
            )

        # 4) 仅终态且非多轮追问提交读缓存
        cached = await runtime.service.cache_get(cache_key) if cacheable else None
        if cached:
            return _hit_response(cached)

        # 4.5) 同键并发未命中合并（singleflight），防止重复扣费
        flight: asyncio.Future | None = None
        if cacheable and settings.ai_cache_enabled:
            for _ in range(2):
                is_leader, candidate = runtime.service.acquire_flight(cache_key)
                if is_leader:
                    flight = candidate
                    break
                wait_timeout = max(resolved_llm.timeout_seconds * 2, 30.0)
                try:
                    shared = await asyncio.wait_for(asyncio.shield(candidate), timeout=wait_timeout)
                except Exception:
                    shared = None
                if isinstance(shared, dict) and shared.get("analysis"):
                    return _hit_response(shared)
                # 前导请求失败或被取消：重新尝试读取缓存或接管执行
                cached_after = await runtime.service.cache_get(cache_key)
                if cached_after:
                    return _hit_response(cached_after)
            if flight is None:
                # 连续等待后前导请求仍在执行：直接返回规则降级，避免重复调用付费大模型
                fallback_text = build_rule_based_analysis(detail)
                if stream:
                    async def _busy_degrade():
                        for piece in chunk_text(fallback_text):
                            yield sse_event(EVENT_TOKEN, {"content": piece})
                        yield sse_event(
                            EVENT_ERROR,
                            {
                                "code": CODE_LLM_DEGRADED,
                                "message": "相同诊断请求正在处理中，已返回基础错因分析",
                                "degraded": True,
                            },
                        )
                    return StreamingResponse(
                        _busy_degrade(),
                        media_type=SSE_CONTENT_TYPE,
                        headers=SSE_HEADERS,
                    )
                return JSONResponse(
                    content=envelope(
                        code=CODE_LLM_DEGRADED,
                        message="llm degraded",
                        data={
                            "analysis": fallback_text,
                            "suggested_code": "",
                            "tool_trace": [],
                            "cached": False,
                            "mock": bool(resolved_llm.mock_mode),
                            "degraded": True,
                            "mode": diagnose_mode,
                            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                        },
                        request_id=request_id,
                    )
                )

        if cacheable:
            AI_CACHE_MISSES_TOTAL.inc()

        # 5) 组装 Agent
        executor = runtime.service.make_executor(detail, request_id, mode=diagnose_mode)
        agent = runtime.service.make_agent(
            detail,
            user_question,
            executor,
            mode=diagnose_mode,
            history=history_dicts,
            mock_mode=resolved_llm.mock_mode,
            backend=resolved_llm.backend,
            provider=resolved_llm.provider_id,
            model=resolved_llm.model,
        )

        # 6) 流式：返回 StreamingResponse 之后才真正发起 LLM / dry-run 调用
        if stream:
            return StreamingResponse(
                _sse_from_agent(agent, runtime, cache_key, cacheable, flight=flight),
                media_type=SSE_CONTENT_TYPE,
                headers=SSE_HEADERS,
            )

        # 7) 非流式：消费完整事件流后返回 JSON 信封
        flight_payload: dict | None = None
        try:
            result, error_data = await _drain_agent(agent)
            degraded = bool(result.degraded or error_data)
            if not degraded and cacheable and result.analysis:
                payload_out = result.cache_payload()
                await runtime.service.cache_put(
                    cache_key, payload_out, AI_CACHE_TTL_SECONDS
                )
                flight_payload = payload_out
        finally:
            if flight is not None:
                runtime.service.finish_flight(cache_key, flight, flight_payload)

        data = {
            "analysis": result.analysis,
            "suggested_code": result.suggested_code,
            "tool_trace": result.tool_trace,
            "cached": False,
            "mock": bool(result.mock),
            "degraded": degraded,
            "mode": result.mode,
            "usage": result.usage.to_dict(),
        }
        if not result.mock:
            data["provider"] = resolved_llm.provider_id
            data["model"] = resolved_llm.model
        if degraded:
            # 契约：降级仍返回 HTTP 200，业务码 50302（避免触发网关熔断）
            return JSONResponse(
                content=envelope(
                    code=CODE_LLM_DEGRADED,
                    message="llm degraded",
                    data=data,
                    request_id=request_id,
                )
            )
        return JSONResponse(
            content=envelope(code=CODE_OK, message="ok", data=data, request_id=request_id)
        )

    return app


app = create_app()

__all__ = ["app", "create_app", "SERVICE_NAME", "json_error"]
