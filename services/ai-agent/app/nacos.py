"""Nacos 2.x HTTP v1 注册与心跳（Python 端统一走 8848 HTTP，不用 gRPC）。

契约细则（docs/03-api-contract.md 第 1 节）：
- 注册 ``POST /nacos/v1/ns/instance``，query 传**裸服务名** ``serviceName=ai-agent``、
  ``groupName=DEFAULT_GROUP``、``ephemeral=true``；``namespaceId`` 为空时不传。
- 心跳 ``PUT /nacos/v1/ns/instance/beat``，``beat`` JSON 必须完整包含
  ``ip``、``port``、``"cluster": "DEFAULT"``、``"serviceName": "DEFAULT_GROUP@@ai-agent"``、
  ``"weight": 1``、``"scheduled": true``；返回 ``code == 20404`` 或非 200 时必须立即重新注册。
- 查询 ``GET /nacos/v1/ns/instance/list`` 遇到 HTTP 404 视为空列表，并过滤 ``healthy && enabled``。
- 启动连接失败要内置指数退避重试，不能只打一行日志就放弃注册。
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import socket
from typing import Any

import httpx

from .config import Settings

logger = logging.getLogger("ai_agent.nacos")

NACOS_OK = 200
NACOS_BEAT_FAILED_CODE = 20404  # 实例不存在，需要立即重新注册


def detect_local_ip() -> str:
    """自动探测容器/主机 IP（向 8.8.8.8 做 UDP connect，不会真的发包）。"""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(0.2)
            sock.connect(("8.8.8.8", 80))
            ip = sock.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except OSError:
        pass
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip:
            return ip
    except OSError:
        pass
    return "127.0.0.1"


def _valid_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


class NacosClient:
    """Nacos HTTP v1 的最小客户端。"""

    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.base_url = f"http://{settings.nacos_addr}"
        self.namespace = settings.namespace
        self.group = settings.nacos_group
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(5.0, connect=2.0),
            transport=transport,
        )

    # —— 参数拼装 ——
    def _ns_params(self) -> dict[str, str]:
        # 契约：namespaceId 为空时不传
        return {"namespaceId": self.namespace} if self.namespace else {}

    def _instance_params(self, service: str) -> dict[str, str]:
        params = {"serviceName": service, "groupName": self.group}
        params.update(self._ns_params())
        return params

    # —— 注册 / 心跳 / 注销 / 查询 ——
    async def register(self, service: str, ip: str, port: int) -> bool:
        params = {
            "serviceName": service,
            "groupName": self.group,
            "ip": ip,
            "port": str(port),
            "ephemeral": "true",
        }
        params.update(self._ns_params())
        try:
            response = await self._client.post(
                f"{self.base_url}/nacos/v1/ns/instance", params=params
            )
        except httpx.HTTPError as exc:
            logger.warning("nacos register error service=%s err=%s", service, exc)
            return False
        if response.status_code != NACOS_OK or response.text.strip().lower() != "ok":
            logger.warning(
                "nacos register failed service=%s status=%s body=%s",
                service,
                response.status_code,
                response.text[:200],
            )
            return False
        return True

    async def beat(self, service: str, ip: str, port: int) -> tuple[bool, int | None]:
        beat_payload = {
            "cluster": "DEFAULT",  # 注意：字段名必须是 cluster，不能写成 clusterName
            "ip": ip,
            "port": port,
            "serviceName": f"{self.group}@@{service}",
            "weight": 1,
            "scheduled": True,
        }
        params = self._instance_params(service)
        params["beat"] = json.dumps(beat_payload, separators=(",", ":"))
        try:
            response = await self._client.put(
                f"{self.base_url}/nacos/v1/ns/instance/beat", params=params
            )
        except httpx.HTTPError as exc:
            logger.warning("nacos beat error service=%s err=%s", service, exc)
            return False, None
        if response.status_code != NACOS_OK:
            logger.warning(
                "nacos beat failed service=%s status=%s", service, response.status_code
            )
            return False, None
        try:
            payload: Any = response.json()
        except ValueError:
            return False, None
        code = payload.get("code") if isinstance(payload, dict) else None
        if code == NACOS_BEAT_FAILED_CODE:
            logger.warning("nacos beat says instance missing (20404) service=%s", service)
            return False, code
        if not isinstance(code, int):
            # 某些版本只返回 clientBeatInterval，没有 code 字段，按 HTTP 200 视为成功
            return True, code
        return code in (10200, 200), code

    async def get_config(self, data_id: str, group: str | None = None) -> str | None:
        """从 Nacos 配置中心读取配置文本（404 或网络异常时返回 None）。"""
        params: dict[str, str] = {"dataId": data_id, "group": group or self.group}
        if self.namespace:
            params["tenant"] = self.namespace
        try:
            response = await self._client.get(
                f"{self.base_url}/nacos/v1/cs/configs", params=params
            )
        except httpx.HTTPError as exc:
            logger.warning("nacos get_config error data_id=%s err=%s", data_id, exc)
            return None
        if response.status_code == 404:
            return None
        if response.status_code != NACOS_OK:
            logger.warning(
                "nacos get_config failed data_id=%s status=%s", data_id, response.status_code
            )
            return None
        return response.text

    async def deregister(self, service: str, ip: str, port: int) -> bool:
        params = self._instance_params(service)
        params.update({"ip": ip, "port": str(port), "ephemeral": "true"})
        try:
            response = await self._client.delete(
                f"{self.base_url}/nacos/v1/ns/instance", params=params
            )
        except httpx.HTTPError as exc:
            logger.warning("nacos deregister error service=%s err=%s", service, exc)
            return False
        return response.status_code == NACOS_OK

    async def list_instances(self, service: str) -> list[dict]:
        params = self._instance_params(service)
        params["ephemeral"] = "true"
        try:
            response = await self._client.get(
                f"{self.base_url}/nacos/v1/ns/instance/list", params=params
            )
        except httpx.HTTPError as exc:
            logger.warning("nacos list error service=%s err=%s", service, exc)
            return []
        if response.status_code == 404:
            # 契约：404 视为空列表
            return []
        if response.status_code != NACOS_OK:
            logger.warning("nacos list failed service=%s status=%s", service, response.status_code)
            return []
        try:
            payload = response.json()
        except ValueError:
            return []
        hosts = payload.get("hosts") if isinstance(payload, dict) else None
        if not isinstance(hosts, list):
            return []
        return [h for h in hosts if isinstance(h, dict) and h.get("healthy") and h.get("enabled")]

    async def close(self) -> None:
        await self._client.aclose()


class NacosRegistry:
    """负责把 ``ai-agent`` 注册到 Nacos 并维持心跳。"""

    def __init__(
        self,
        settings: Settings,
        client: NacosClient | None = None,
    ) -> None:
        self.settings = settings
        self.service = settings.service_name
        self.port = settings.service_port
        self.client = client or NacosClient(settings)
        register_ip = (settings.register_ip or "").strip()
        if register_ip and not _valid_ip(register_ip):
            logger.warning("REGISTER_IP %r 不是合法 IP，回退到自动探测", register_ip)
            register_ip = ""
        self.ip = register_ip or detect_local_ip()
        self._registered = False
        self._stopping = False
        self._register_task: asyncio.Task | None = None
        self._beat_task: asyncio.Task | None = None

    @property
    def registered(self) -> bool:
        return self._registered

    async def start(self) -> None:
        self._stopping = False
        if self._register_task is None:
            self._register_task = asyncio.create_task(
                self._registration_loop(), name="nacos-register"
            )
        if self._beat_task is None:
            self._beat_task = asyncio.create_task(self._beat_loop(), name="nacos-heartbeat")

    async def _registration_loop(self) -> None:
        """启动注册：指数退避重试直到成功（绝不允许只打一行日志就放弃）。"""
        delay = 1.0
        while not self._stopping and not self._registered:
            try:
                if await self.client.register(self.service, self.ip, self.port):
                    self._registered = True
                    logger.info(
                        "registered to nacos service=%s ip=%s port=%s namespace=%r",
                        self.service,
                        self.ip,
                        self.port,
                        self.settings.namespace,
                    )
                    return
            except Exception as exc:  # pragma: no cover - 防御性
                logger.warning("register attempt failed: %s", exc)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 5.0)

    async def _reregister(self) -> None:
        """心跳失败后立即重新注册（带指数退避）。"""
        delay = 1.0
        while not self._stopping and not self._registered:
            try:
                if await self.client.register(self.service, self.ip, self.port):
                    self._registered = True
                    logger.info("re-registered to nacos service=%s", self.service)
                    return
            except Exception as exc:  # pragma: no cover - 防御性
                logger.warning("re-register attempt failed: %s", exc)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 5.0)

    async def _beat_loop(self) -> None:
        interval = max(1.0, float(self.settings.nacos_heartbeat_seconds))
        while not self._stopping:
            await asyncio.sleep(interval)
            if self._stopping or not self._registered:
                continue
            try:
                ok, code = await self.client.beat(self.service, self.ip, self.port)
            except Exception as exc:  # pragma: no cover - 防御性
                logger.warning("beat exception: %s", exc)
                ok, code = False, None
            if not ok:
                self._registered = False
                logger.warning(
                    "nacos heartbeat failed (code=%s)，立即重新注册 service=%s", code, self.service
                )
                await self._reregister()

    async def stop(self) -> None:
        self._stopping = True
        tasks = [t for t in (self._register_task, self._beat_task) if t is not None]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._register_task = None
        self._beat_task = None
        if self.settings.nacos_deregister_on_exit and self._registered:
            try:
                await self.client.deregister(self.service, self.ip, self.port)
                logger.info("deregistered from nacos service=%s", self.service)
            except Exception as exc:  # pragma: no cover - 防御性
                logger.warning("deregister failed: %s", exc)
        await self.client.close()
