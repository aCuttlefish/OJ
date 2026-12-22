"""problem-submission 内部接口客户端（``GET testcases`` / ``PUT status``）。

- 所有 ``/internal/v1/*`` 请求必须携带 ``X-Internal-Token: <INTERNAL_API_TOKEN>``；
- 地址解析支持 ``DISCOVERY_MODE=static``（直连 PROBLEM_SERVICE_URL）与 ``nacos``（服务发现、轮询、过滤 healthy && enabled）。
"""

from __future__ import annotations

import logging
import time
import uuid
from collections import defaultdict
from typing import Optional

import httpx

from .config import Settings
from .nacos import NacosClient

logger = logging.getLogger("judge_worker.clients")

SERVICE_PROBLEM = "problem-submission"
DISCOVERY_CACHE_TTL_SECONDS = 5.0


class ServiceUnavailable(RuntimeError):
    """服务发现找不到任何健康实例。"""

    def __init__(self, service: str) -> None:
        super().__init__(f"no healthy instance for service {service}")
        self.service = service


class ProblemClientError(RuntimeError):
    """problem-submission 调用失败（网络、HTTP 或业务码异常）。"""


class ProblemResolver:
    """解析 problem-submission 的基础地址（static 直连 / nacos 发现 + 轮询）。"""

    def __init__(self, settings: Settings, nacos_client: Optional[NacosClient] = None) -> None:
        self.settings = settings
        self._nacos = nacos_client
        self._cache: dict[str, tuple[float, list[str]]] = {}
        self._rr: dict[str, int] = defaultdict(int)

    @staticmethod
    def _hosts_to_urls(hosts: list[dict]) -> list[str]:
        urls: list[str] = []
        for host in hosts:
            ip = host.get("ip")
            port = host.get("port")
            if ip and port:
                urls.append(f"http://{ip}:{port}")
        return urls

    def base_url(self) -> str:
        """返回本次请求使用的基础地址（不含结尾斜杠），nacos 模式下多实例轮询。"""
        if not self.settings.use_nacos:
            return self.settings.problem_service_url
        if self._nacos is None:
            raise ServiceUnavailable(SERVICE_PROBLEM)

        now = time.monotonic()
        cached = self._cache.get(SERVICE_PROBLEM)
        urls: list[str] = []
        if cached and now < cached[0] and cached[1]:
            urls = cached[1]
        else:
            try:
                hosts = self._nacos.list_instances(SERVICE_PROBLEM)
            except Exception as exc:  # pragma: no cover - 防御性
                logger.warning("discover %s failed: %s", SERVICE_PROBLEM, exc)
                hosts = []
            urls = self._hosts_to_urls(hosts)
            if urls:
                self._cache[SERVICE_PROBLEM] = (now + DISCOVERY_CACHE_TTL_SECONDS, urls)
            elif cached and cached[1]:
                # 本次没查到实例：手里还有过期缓存就先用着，避免抖动
                logger.warning("discover %s empty, fallback to stale cache", SERVICE_PROBLEM)
                urls = cached[1]

        if not urls:
            raise ServiceUnavailable(SERVICE_PROBLEM)
        index = self._rr[SERVICE_PROBLEM] % len(urls)
        self._rr[SERVICE_PROBLEM] = index + 1
        return urls[index]


class ProblemClient:
    """调用 problem-submission 的内部接口（单次请求，重试由 Processor 负责）。"""

    def __init__(
        self,
        settings: Settings,
        resolver: ProblemResolver,
        transport: Optional[httpx.BaseTransport] = None,
    ) -> None:
        self.settings = settings
        self.resolver = resolver
        self._client = httpx.Client(
            timeout=httpx.Timeout(settings.problem_timeout_seconds, connect=2.0),
            transport=transport,
        )

    def _headers(self) -> dict[str, str]:
        return {
            "X-Internal-Token": self.settings.internal_api_token,
            "X-Request-Id": str(uuid.uuid4()),
        }

    def fetch_testcases(self, problem_id: int) -> dict:
        """GET /internal/v1/problems/:id/testcases，返回 data（含 time_limit_ms / memory_limit_mb / test_cases）。"""
        url = f"{self.resolver.base_url()}/internal/v1/problems/{problem_id}/testcases"
        try:
            response = self._client.get(url, headers=self._headers())
        except (httpx.HTTPError, ServiceUnavailable) as exc:
            raise ProblemClientError(f"拉取测试用例失败：{exc}") from exc
        if response.status_code != 200:
            raise ProblemClientError(f"problem-submission 返回 HTTP {response.status_code}")
        try:
            body = response.json()
        except ValueError as exc:
            raise ProblemClientError("problem-submission 返回了非 JSON 响应") from exc
        if not isinstance(body, dict) or body.get("code") != 0:
            code = body.get("code") if isinstance(body, dict) else None
            raise ProblemClientError(f"problem-submission 返回业务码 {code}")
        data = body.get("data")
        if not isinstance(data, dict):
            raise ProblemClientError("problem-submission 响应缺少 data")
        return data

    def update_status(self, submission_id: int, payload: dict) -> None:
        """PUT /internal/v1/submissions/:id/status，失败抛 ProblemClientError。"""
        url = f"{self.resolver.base_url()}/internal/v1/submissions/{submission_id}/status"
        try:
            response = self._client.put(url, headers=self._headers(), json=payload)
        except (httpx.HTTPError, ServiceUnavailable) as exc:
            raise ProblemClientError(f"回写判题状态失败：{exc}") from exc
        if response.status_code != 200:
            raise ProblemClientError(f"problem-submission 返回 HTTP {response.status_code}")
        try:
            body = response.json()
        except ValueError as exc:
            raise ProblemClientError("problem-submission 返回了非 JSON 响应") from exc
        if not isinstance(body, dict) or body.get("code") != 0:
            code = body.get("code") if isinstance(body, dict) else None
            raise ProblemClientError(f"problem-submission 返回业务码 {code}")

    def close(self) -> None:
        self._client.close()
