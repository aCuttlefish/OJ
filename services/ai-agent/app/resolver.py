"""下游服务地址解析：``DISCOVERY_MODE=nacos`` 走 Nacos 服务发现，``static`` 走环境变量直连。

``judge-worker`` 可能有多个副本实例，这里用轮询（round-robin）在健康实例间分摊请求。
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict

from .config import Settings
from .nacos import NacosRegistry

logger = logging.getLogger("ai_agent.resolver")

SERVICE_PROBLEM = "problem-submission"
SERVICE_JUDGE = "judge-worker"

# 实例列表本地缓存时间，避免每次请求都打 Nacos
DISCOVERY_CACHE_TTL_SECONDS = 5.0


class ServiceUnavailable(RuntimeError):
    """服务发现找不到任何健康实例。"""

    def __init__(self, service: str) -> None:
        super().__init__(f"no healthy instance for service {service}")
        self.service = service


class ServiceResolver:
    def __init__(self, settings: Settings, registry: NacosRegistry | None = None) -> None:
        self.settings = settings
        self.registry = registry
        self._cache: dict[str, tuple[float, list[str]]] = {}
        self._rr: dict[str, int] = defaultdict(int)

    def _static_url(self, service: str) -> str:
        if service == SERVICE_PROBLEM:
            return self.settings.problem_service_url
        if service == SERVICE_JUDGE:
            return self.settings.judge_service_url
        raise ServiceUnavailable(service)

    def _hosts_to_urls(self, hosts: list[dict]) -> list[str]:
        urls: list[str] = []
        for host in hosts:
            ip = host.get("ip")
            port = host.get("port")
            if ip and port:
                urls.append(f"http://{ip}:{port}")
        return urls

    async def urls(self, service: str) -> list[str]:
        """返回该服务的候选基础地址列表（不含结尾斜杠）。"""
        if not self.settings.use_nacos:
            return [self._static_url(service)]
        if self.registry is None:
            raise ServiceUnavailable(service)

        now = time.monotonic()
        cached = self._cache.get(service)
        if cached and now < cached[0] and cached[1]:
            return cached[1]

        try:
            hosts = await self.registry.client.list_instances(service)
        except Exception as exc:  # pragma: no cover - 防御性
            logger.warning("discover %s failed: %s", service, exc)
            hosts = []

        urls = self._hosts_to_urls(hosts)
        if urls:
            self._cache[service] = (now + DISCOVERY_CACHE_TTL_SECONDS, urls)
            return urls

        # 本次没查到实例：如果手里还有过期缓存，先顶着用，避免抖动
        if cached and cached[1]:
            logger.warning("discover %s empty, fallback to stale cache", service)
            return cached[1]
        raise ServiceUnavailable(service)

    async def base_url(self, service: str) -> str:
        """轮询挑一个实例地址。"""
        candidates = await self.urls(service)
        index = self._rr[service] % len(candidates)
        self._rr[service] = index + 1
        return candidates[index]
