"""pytest 公共夹具：可注入的下游 Mock HTTP 服务、应用工厂与 SSE 解析工具。"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from contextlib import asynccontextmanager
from copy import deepcopy
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.cache import MemoryCache  # noqa: E402
from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402

INTERNAL_TOKEN = "unit-test-internal-token"
PROBLEM_BASE = "http://problem-submission:8081"
JUDGE_BASE = "http://judge-worker:8083"

# 默认的“超时提交”上下文（字段严格对齐 docs/03 的 /internal/v1/submissions/:id/detail）
DETAIL_TLE: dict[str, Any] = {
    "id": 1001,
    "user_id": 2,
    "problem_id": 5,
    "problem_title": "Count Primes（区间质数统计）",
    "problem_description": "给定 n，统计不超过 n 的质数个数。",
    "input_desc": "第一行一个整数 n (1 <= n <= 200000)",
    "output_desc": "输出一个整数表示质数个数",
    "samples": [{"input": "10\n", "output": "4\n"}],
    "time_limit_ms": 1000,
    "memory_limit_mb": 256,
    "language": "python",
    "code": "import sys\n\ndef count(n):\n    c = 0\n    for i in range(2, n + 1):\n        for j in range(2, i):\n            if i % j == 0:\n                break\n        else:\n            c += 1\n    return c\n\nprint(count(int(input())))\n",
    "status": "TLE",
    "time_ms": 1005,
    "memory_kb": 14320,
    "passed_cases": 5,
    "total_cases": 6,
    "error_output": "",
    "failed_case": {
        "case_index": 6,
        "input": "200000\n",
        "expected": "17984",
        "actual": "",
    },
}

DRY_RUN_TLE_RESULT: dict[str, Any] = {
    "status": "TLE",
    "stdout": "",
    "stderr": "",
    "time_ms": 1000,
    "memory_kb": 14320,
}

DRY_RUN_AC_RESULT: dict[str, Any] = {
    "status": "AC",
    "stdout": "17984\n",
    "stderr": "",
    "time_ms": 48,
    "memory_kb": 12800,
}


def make_settings(**overrides: Any) -> Settings:
    """构造测试用配置（默认：static 发现 + Mock 模式 + 无外网）。"""
    base: dict[str, Any] = {
        "service_name": "ai-agent",
        "service_port": 8082,
        "discovery_mode": "static",
        "problem_service_url": PROBLEM_BASE,
        "judge_service_url": JUDGE_BASE,
        "internal_api_token": INTERNAL_TOKEN,
        "llm_mock_mode": True,
        "llm_api_key": "",
        "llm_base_url": "http://llm.invalid/v1",
        "llm_model": "deepseek-chat",
        "llm_timeout_seconds": 2.0,
        "ai_cache_enabled": True,
        "max_tool_rounds": 4,
    }
    base.update(overrides)
    return Settings(**base)


class DownstreamStub:
    """用 httpx.MockTransport 模拟 problem-submission 与 judge-worker。"""

    def __init__(
        self,
        detail: dict[str, Any] | None = None,
        dry_run: dict[str, Any] | None = None,
        problem_status: int = 200,
    ) -> None:
        self.detail = deepcopy(detail) if detail is not None else None
        self.dry_run_result = deepcopy(dry_run) if dry_run is not None else {}
        self.problem_status = problem_status
        self.problem_requests: list[dict[str, Any]] = []
        self.judge_requests: list[dict[str, Any]] = []

    # —— problem-submission ——
    def problem_handler(self, request: httpx.Request) -> httpx.Response:
        self.problem_requests.append(
            {
                "method": request.method,
                "path": request.url.path,
                "headers": dict(request.headers),
            }
        )
        if self.problem_status != 200:
            return httpx.Response(self.problem_status, json={"code": 50001, "message": "boom"})
        prefix = "/internal/v1/submissions/"
        path = request.url.path
        if not (path.startswith(prefix) and path.endswith("/detail")):
            return httpx.Response(404, json={"code": 40401, "message": "not found", "data": {}})
        try:
            submission_id = int(path[len(prefix) : -len("/detail")])
        except ValueError:
            return httpx.Response(400, json={"code": 40001, "message": "bad id"})
        if self.detail is None or submission_id != int(self.detail.get("id", -1)):
            return httpx.Response(
                404,
                json={"code": 40401, "message": "submission not found", "data": {}},
            )
        return httpx.Response(
            200,
            json={"code": 0, "message": "ok", "data": self.detail, "request_id": "stub"},
        )

    # —— judge-worker ——
    def judge_handler(self, request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8")) if request.content else {}
        self.judge_requests.append(
            {
                "method": request.method,
                "path": request.url.path,
                "headers": dict(request.headers),
                "json": payload,
            }
        )
        return httpx.Response(
            200,
            json={"code": 0, "message": "ok", "data": self.dry_run_result, "request_id": "stub"},
        )

    # —— transports ——
    def problem_transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.problem_handler)

    def judge_transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.judge_handler)


def build_app(
    stub: DownstreamStub,
    *,
    settings: Settings | None = None,
    cache: MemoryCache | None = None,
    llm_backend: Any = None,
):
    """构造一个注入了 Mock 下游的应用实例。"""
    effective_settings = settings or make_settings()
    effective_cache = cache if cache is not None else MemoryCache()
    app = create_app(
        effective_settings,
        problem_transport=stub.problem_transport(),
        judge_transport=stub.judge_transport(),
        cache=effective_cache,
        llm_backend=llm_backend,
    )
    return app, effective_settings, effective_cache


@asynccontextmanager
async def app_client(app):
    """在 ASGITransport 上运行应用（手动驱动 lifespan）。"""
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://ai-agent", timeout=30.0
        ) as client:
            yield client


def run(coro):
    """同步测试里执行协程（不依赖 pytest-asyncio）。"""
    return asyncio.run(coro)


def parse_sse(body: str) -> list[dict[str, Any]]:
    """把 SSE 响应体解析成 [{"event": name, "data": {...}}]。"""
    events: list[dict[str, Any]] = []
    for frame in body.split("\n\n"):
        frame = frame.strip("\n")
        if not frame:
            continue
        name: str | None = None
        data: Any = None
        for line in frame.split("\n"):
            if line.startswith("event:"):
                name = line[len("event:") :].strip()
            elif line.startswith("data:"):
                data = json.loads(line[len("data:") :].strip())
        if name is not None:
            events.append({"event": name, "data": data})
    return events


async def post_stream(client: httpx.AsyncClient, payload: dict, headers: dict | None = None):
    """发起一次流式诊断请求，返回 (status, headers, 事件列表)。"""
    base_headers = {
        "X-User-Id": "2",
        "X-User-Role": "user",
        "X-Request-Id": "test-request-id",
    }
    if headers:
        base_headers.update(headers)
    async with client.stream(
        "POST", "/api/v1/ai/diagnose", json=payload, headers=base_headers
    ) as response:
        body = "".join([chunk async for chunk in response.aiter_text()])
        return response.status_code, dict(response.headers), parse_sse(body), body


def event_names(events: list[dict[str, Any]]) -> list[str]:
    return [event["event"] for event in events]


def tokens_text(events: list[dict[str, Any]]) -> str:
    return "".join(
        event["data"]["content"] for event in events if event["event"] == "token"
    )


# --------------------------------------------------------------------------- #
# 假 LLM 后端：用于验证真实模式的多轮 Tool Calling 与超时降级
# --------------------------------------------------------------------------- #
from app.llm import LLMError, StreamChunk, ToolCallDelta  # noqa: E402


def make_tool_call_chunks(
    call_id: str, name: str, args: dict, index: int = 0, parts: int = 3
) -> list[StreamChunk]:
    """把一次 tool_call 拆成多个流式分片（模拟真实的 delta.tool_calls）。"""
    raw = json.dumps(args, ensure_ascii=False)
    size = max(1, len(raw) // max(1, parts))
    pieces = [raw[i : i + size] for i in range(0, len(raw), size)] or ["{}"]
    chunks: list[StreamChunk] = []
    for position, piece in enumerate(pieces):
        chunks.append(
            StreamChunk(
                tool_call_deltas=[
                    ToolCallDelta(
                        index=index,
                        id=call_id if position == 0 else None,
                        name=name if position == 0 else None,
                        arguments=piece,
                    )
                ]
            )
        )
    return chunks


def make_token_chunks(text: str, size: int = 6) -> list[StreamChunk]:
    return [StreamChunk(content=text[i : i + size]) for i in range(0, len(text), size)]


class ScriptedBackend:
    """按脚本逐轮返回内容的假 LLM 后端。"""

    def __init__(self, rounds: list[list[StreamChunk]]) -> None:
        self.rounds = [list(round_) for round_ in rounds]
        self.messages_history: list[list[dict]] = []
        self.tools_seen: list[Any] = []

    def open_stream(self, messages: list[dict], tools=None):
        self.messages_history.append(deepcopy(messages))
        self.tools_seen.append(tools)
        chunks = self.rounds.pop(0) if self.rounds else []

        async def generator():
            for chunk in chunks:
                yield chunk

        return generator()


class FailingBackend:
    """模拟云端 LLM 超时 / 限流 / 鉴权失败。"""

    def __init__(self, message: str = "APITimeoutError: Request timed out") -> None:
        self.message = message

    def open_stream(self, messages: list[dict], tools=None):
        async def generator():
            raise LLMError(self.message)
            yield StreamChunk()  # pragma: no cover

        return generator()


# 测试期间把日志压到 WARNING，避免刷屏
logging.getLogger("ai_agent").setLevel(logging.WARNING)
