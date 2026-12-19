"""Redis 诊断结果缓存。

契约（docs/03 第 8 节）：Key = ``oj:ai:cache:{sha256}``，TTL 3600s，仅终态提交读/写。
Redis 是 ai-agent 的**可降级依赖**：连不上时所有缓存操作 fail-open（当作未命中），绝不阻断诊断主流程。
"""

from __future__ import annotations

import json
import logging
from typing import Any, Protocol

logger = logging.getLogger("ai_agent.cache")


class CacheBackend(Protocol):
    async def get_json(self, key: str) -> dict | None: ...
    async def set_json(self, key: str, value: dict, ttl: int) -> None: ...
    async def ping(self) -> bool: ...
    async def close(self) -> None: ...


class NullCache:
    """缓存禁用时使用：永远未命中，永不报错。"""

    async def get_json(self, key: str) -> dict | None:
        return None

    async def set_json(self, key: str, value: dict, ttl: int) -> None:
        return None

    async def ping(self) -> bool:
        return True

    async def close(self) -> None:
        return None


class RedisCache:
    """基于 redis.asyncio 的缓存实现（惰性建连 + fail-open）。"""

    def __init__(self, url: str) -> None:
        self._url = url
        self._client: Any | None = None

    def _get_client(self):
        if self._client is None:
            import redis.asyncio as aioredis  # 延迟导入，避免测试环境无 redis 包时导入失败

            self._client = aioredis.from_url(
                self._url,
                decode_responses=True,
                socket_connect_timeout=2.0,
                socket_timeout=2.0,
                health_check_interval=30,
            )
        return self._client

    async def get_json(self, key: str) -> dict | None:
        try:
            raw = await self._get_client().get(key)
        except Exception as exc:  # 缓存故障不抛给调用方
            logger.warning("redis get failed key=%s err=%s", key, exc)
            return None
        if not raw:
            return None
        try:
            value = json.loads(raw)
        except (TypeError, ValueError):
            logger.warning("redis cached value is not valid json key=%s", key)
            return None
        return value if isinstance(value, dict) else None

    async def set_json(self, key: str, value: dict, ttl: int) -> None:
        try:
            payload = json.dumps(value, ensure_ascii=False)
            await self._get_client().set(key, payload, ex=max(1, int(ttl)))
        except Exception as exc:
            logger.warning("redis set failed key=%s err=%s", key, exc)

    async def ping(self) -> bool:
        try:
            return bool(await self._get_client().ping())
        except Exception:
            return False

    async def close(self) -> None:
        if self._client is not None:
            try:
                await self._client.aclose()
            except Exception:  # pragma: no cover - 关闭失败不应影响进程退出
                pass
            self._client = None


class MemoryCache:
    """内存缓存：用于自动化测试与本地无 Redis 调试。"""

    def __init__(self, healthy: bool = True) -> None:
        self.store: dict[str, tuple[dict, int]] = {}
        self.healthy = healthy
        self.hits = 0
        self.misses = 0

    async def get_json(self, key: str) -> dict | None:
        item = self.store.get(key)
        if item is None:
            self.misses += 1
            return None
        self.hits += 1
        return item[0]

    async def set_json(self, key: str, value: dict, ttl: int) -> None:
        self.store[key] = (value, ttl)

    async def ping(self) -> bool:
        return self.healthy

    async def close(self) -> None:
        return None
