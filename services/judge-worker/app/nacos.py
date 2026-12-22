"""Nacos 2.x HTTP v1 注册、心跳与查询（Python 端统一走 8848 HTTP，不用 gRPC）。

契约细则（docs/03-api-contract.md 第 1 节）：
- 注册 ``POST /nacos/v1/ns/instance``，query 传**裸服务名** ``serviceName=judge-worker``、
  ``groupName=DEFAULT_GROUP``、``ephemeral=true``；``namespaceId`` 为空时不传。
- 心跳 ``PUT /nacos/v1/ns/instance/beat``，``beat`` JSON 必须完整包含
  ``ip``、``port``、``"cluster": "DEFAULT"``、``"serviceName": "DEFAULT_GROUP@@judge-worker"``、
  ``"weight": 1``、``"scheduled": true``；返回 ``code == 20404`` 或非 200 时必须立即重新注册。
- 查询 ``GET /nacos/v1/ns/instance/list`` 遇到 HTTP 404 视为空列表，并过滤 ``healthy && enabled``。
- 启动连接失败要内置指数退避重试，不能只打一行日志就放弃注册。
- 仅当 ``NACOS_DEREGISTER_ON_EXIT != "false"`` 时退出注销。
"""

from __future__ import annotations

import ipaddress
import json
import logging
import socket
import threading
from typing import Any, Optional

import httpx

from .config import Settings

logger = logging.getLogger("judge_worker.nacos")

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
    """Nacos HTTP v1 的最小同步客户端。"""

    def __init__(self, settings: Settings, transport: Optional[httpx.BaseTransport] = None) -> None:
        self.base_url = f"http://{settings.nacos_addr}"
        self.namespace = settings.namespace
        self.group = settings.nacos_group
        self._client = httpx.Client(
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
    def register(self, service: str, ip: str, port: int) -> bool:
        params = {
            "serviceName": service,
            "groupName": self.group,
            "ip": ip,
            "port": str(port),
            "ephemeral": "true",
        }
        params.update(self._ns_params())
        try:
            response = self._client.post(f"{self.base_url}/nacos/v1/ns/instance", params=params)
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

    def beat(self, service: str, ip: str, port: int) -> tuple[bool, Optional[int]]:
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
            response = self._client.put(
                f"{self.base_url}/nacos/v1/ns/instance/beat", params=params
            )
        except httpx.HTTPError as exc:
            logger.warning("nacos beat error service=%s err=%s", service, exc)
            return False, None
        if response.status_code != NACOS_OK:
            logger.warning("nacos beat failed service=%s status=%s", service, response.status_code)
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

    def deregister(self, service: str, ip: str, port: int) -> bool:
        params = self._instance_params(service)
        params.update({"ip": ip, "port": str(port), "ephemeral": "true"})
        try:
            response = self._client.delete(
                f"{self.base_url}/nacos/v1/ns/instance", params=params
            )
        except httpx.HTTPError as exc:
            logger.warning("nacos deregister error service=%s err=%s", service, exc)
            return False
        return response.status_code == NACOS_OK

    def list_instances(self, service: str) -> list[dict]:
        params = self._instance_params(service)
        params["ephemeral"] = "true"
        try:
            response = self._client.get(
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

    def close(self) -> None:
        self._client.close()


class NacosRegistry:
    """后台线程：把 ``judge-worker`` 注册到 Nacos，每 5 秒心跳保活，失败立即重注册。"""

    def __init__(self, settings: Settings, client: Optional[NacosClient] = None) -> None:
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
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._state_lock = threading.Lock()
        self._closed = False
        self.register_retry_initial_seconds = 1.0

    @property
    def registered(self) -> bool:
        with self._state_lock:
            return self._registered

    def _set_registered(self, value: bool) -> None:
        with self._state_lock:
            self._registered = value

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, name="nacos-registry", daemon=True)
        self._thread.start()

    def _safe_register(self) -> bool:
        try:
            return bool(self.client.register(self.service, self.ip, self.port))
        except Exception as exc:  # pragma: no cover - 防御性
            logger.warning("register attempt failed: %s", exc)
            return False

    def _safe_beat(self) -> tuple[bool, Optional[int]]:
        try:
            return self.client.beat(self.service, self.ip, self.port)
        except Exception as exc:  # pragma: no cover - 防御性
            logger.warning("beat exception: %s", exc)
            return False, None

    def _run(self) -> None:
        delay = self.register_retry_initial_seconds
        interval = max(0.01, float(self.settings.nacos_heartbeat_seconds))
        try:
            while not self._stop_event.is_set():
                if not self.registered:
                    if self._safe_register():
                        self._set_registered(True)
                        delay = self.register_retry_initial_seconds
                        logger.info(
                            "registered to nacos service=%s ip=%s port=%s namespace=%r",
                            self.service, self.ip, self.port, self.settings.namespace,
                        )
                    else:
                        if self._stop_event.wait(delay):
                            break
                        delay = min(delay * 2, 5.0)
                    continue

                if self._stop_event.wait(interval):
                    break
                ok, code = self._safe_beat()
                if not ok:
                    self._set_registered(False)
                    delay = self.register_retry_initial_seconds
                    logger.warning(
                        "nacos heartbeat failed (code=%s)，立即重新注册 service=%s", code, self.service
                    )
        finally:
            if (
                self.settings.nacos_deregister_on_exit
                and self.registered
            ):
                try:
                    if self.client.deregister(self.service, self.ip, self.port):
                        logger.info("deregistered from nacos service=%s", self.service)
                except Exception as exc:  # pragma: no cover - 防御性
                    logger.warning("deregister failed: %s", exc)
            self._set_registered(False)
            try:
                self.client.close()
            except Exception:  # pragma: no cover - 防御性
                pass
            self._closed = True

    def stop(self) -> None:
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=5.0)
        if thread is None and not self._closed:
            # 线程从未启动：仍需按配置尝试注销并关闭客户端
            if self.settings.nacos_deregister_on_exit and self.registered:
                try:
                    self.client.deregister(self.service, self.ip, self.port)
                except Exception:  # pragma: no cover - 防御性
                    pass
            self._set_registered(False)
            try:
                self.client.close()
            except Exception:  # pragma: no cover - 防御性
                pass
            self._closed = True
        self._thread = None
