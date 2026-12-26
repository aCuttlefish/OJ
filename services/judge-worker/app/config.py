"""服务配置：全部来自环境变量，与仓库 `.env.example` 严格对齐。

设计约束（见 docs/03-api-contract.md 与 AGENTS.md）：
- 进程内部固定监听 ``SERVICE_PORT``（默认 8083），绝不读取 ``JUDGE_WORKER_PORT`` 这类宿主机映射变量。
- ``DISCOVERY_MODE`` 只支持 ``nacos`` / ``static``。
- ``NACOS_NAMESPACE`` 若被误填成 ``"public"``，必须规范化为 ``""``（Nacos 2.x 默认命名空间的真实 id 是空串）。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from urllib.parse import quote

# —— 冻结常量（与 docs/03-api-contract.md 对齐）——
SERVICE_NAME = "judge-worker"
DEFAULT_SERVICE_PORT = 8083

DEFAULT_TIME_MS = 2000
DEFAULT_MEMORY_MB = 256
DEFAULT_CONCURRENCY = 1
DEFAULT_MAX_CODE_BYTES = 65536

# 判题状态枚举（严格全大写）
STATUS_PENDING = "PENDING"
STATUS_JUDGING = "JUDGING"
STATUS_AC = "AC"
STATUS_WA = "WA"
STATUS_TLE = "TLE"
STATUS_MLE = "MLE"
STATUS_RE = "RE"
STATUS_CE = "CE"
STATUS_SE = "SE"

TERMINAL_STATUSES = frozenset(
    {STATUS_AC, STATUS_WA, STATUS_TLE, STATUS_MLE, STATUS_RE, STATUS_CE, STATUS_SE}
)

SUPPORTED_LANGUAGES = frozenset({"python", "cpp"})


class ConfigError(RuntimeError):
    """配置项非法。"""


def _str(name: str, default: str = "") -> str:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip()


def _int(name: str, default: int) -> int:
    raw = _str(name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:  # 环境变量写错时给出一眼能看懂的报错
        raise ConfigError(f"环境变量 {name} 必须是整数，当前值：{raw!r}") from exc


def _float(name: str, default: float) -> float:
    raw = _str(name)
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ConfigError(f"环境变量 {name} 必须是数字，当前值：{raw!r}") from exc


def _bool(name: str, default: bool) -> bool:
    raw = _str(name).lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def normalize_namespace(value: str) -> str:
    """Nacos 2.x 的 public 命名空间真实 id 为空字符串。"""
    value = (value or "").strip()
    if value.lower() in {"public", '""', "''"}:
        return ""
    return value


def strip_http_scheme(addr: str) -> str:
    """Nacos 地址可能被写成 ``http://nacos:8848`` 或带尾斜杠，统一剥离。"""
    addr = (addr or "").strip()
    for prefix in ("http://", "https://"):
        if addr.lower().startswith(prefix):
            addr = addr[len(prefix) :]
            break
    return addr.rstrip("/")


def _url(name: str, default: str) -> str:
    return _str(name, default).rstrip("/")


@dataclass(frozen=True)
class Settings:
    """一次进程运行所需的全部配置（不可变，便于在测试中直接构造）。"""

    # --- 基础 ---
    service_name: str = SERVICE_NAME
    service_port: int = DEFAULT_SERVICE_PORT
    log_level: str = "INFO"

    # --- 服务发现 ---
    discovery_mode: str = "static"  # nacos | static
    nacos_addr: str = "nacos:8848"
    nacos_namespace: str = ""
    nacos_group: str = "DEFAULT_GROUP"
    register_ip: str = ""
    nacos_deregister_on_exit: bool = True
    nacos_heartbeat_seconds: float = 5.0

    # --- 下游静态地址（DISCOVERY_MODE=static 时使用）---
    problem_service_url: str = "http://problem-submission:8081"
    problem_timeout_seconds: float = 5.0

    # --- 内部接口鉴权 ---
    internal_api_token: str = ""

    # --- RabbitMQ ---
    rabbitmq_host: str = "rabbitmq"
    rabbitmq_port: int = 5672
    rabbitmq_user: str = "oj_mq"
    rabbitmq_password: str = ""
    rabbitmq_vhost: str = "/"
    rabbitmq_exchange: str = "oj.judge.exchange"
    rabbitmq_queue: str = "oj.judge.queue"
    rabbitmq_routing_key: str = "judge.task"

    # --- 判题沙箱 ---
    judge_default_time_ms: int = DEFAULT_TIME_MS
    judge_default_memory_mb: int = DEFAULT_MEMORY_MB
    judge_concurrency: int = DEFAULT_CONCURRENCY
    judge_max_code_bytes: int = DEFAULT_MAX_CODE_BYTES
    compile_timeout_seconds: float = 10.0

    @classmethod
    def from_env(cls) -> "Settings":
        """从进程环境变量读取配置（进程启动时调用一次）。"""
        settings = cls(
            service_port=_int("SERVICE_PORT", DEFAULT_SERVICE_PORT),
            log_level=_str("LOG_LEVEL", "INFO").upper(),
            discovery_mode=_str("DISCOVERY_MODE", "static").lower(),
            nacos_addr=strip_http_scheme(_str("NACOS_ADDR", "nacos:8848")),
            nacos_namespace=normalize_namespace(_str("NACOS_NAMESPACE", "")),
            nacos_group=_str("NACOS_GROUP", "DEFAULT_GROUP"),
            register_ip=_str("REGISTER_IP", ""),
            nacos_deregister_on_exit=_bool("NACOS_DEREGISTER_ON_EXIT", True),
            nacos_heartbeat_seconds=_float("NACOS_HEARTBEAT_SECONDS", 5.0),
            problem_service_url=_url("PROBLEM_SERVICE_URL", "http://problem-submission:8081"),
            internal_api_token=_str("INTERNAL_API_TOKEN", ""),
            rabbitmq_host=_str("RABBITMQ_HOST", "rabbitmq"),
            rabbitmq_port=_int("RABBITMQ_PORT", 5672),
            rabbitmq_user=_str("RABBITMQ_USER", "oj_mq"),
            rabbitmq_password=_str("RABBITMQ_PASSWORD", ""),
            rabbitmq_vhost=_str("RABBITMQ_VHOST", "/"),
            rabbitmq_exchange=_str("RABBITMQ_EXCHANGE", "oj.judge.exchange"),
            rabbitmq_queue=_str("RABBITMQ_QUEUE", "oj.judge.queue"),
            rabbitmq_routing_key=_str("RABBITMQ_ROUTING_KEY", "judge.task"),
            judge_default_time_ms=_int("JUDGE_DEFAULT_TIME_MS", DEFAULT_TIME_MS),
            judge_default_memory_mb=_int("JUDGE_DEFAULT_MEMORY_MB", DEFAULT_MEMORY_MB),
            judge_concurrency=_int("JUDGE_CONCURRENCY", DEFAULT_CONCURRENCY),
            judge_max_code_bytes=_int("JUDGE_MAX_CODE_BYTES", DEFAULT_MAX_CODE_BYTES),
        )
        if settings.discovery_mode not in {"nacos", "static"}:
            raise ConfigError(
                f"DISCOVERY_MODE 只能是 nacos 或 static，当前值：{settings.discovery_mode!r}"
            )
        if settings.judge_concurrency < 1:
            raise ConfigError("JUDGE_CONCURRENCY 必须 >= 1")
        if settings.judge_default_time_ms < 1 or settings.judge_default_memory_mb < 1:
            raise ConfigError("JUDGE_DEFAULT_TIME_MS / JUDGE_DEFAULT_MEMORY_MB 必须 >= 1")
        if settings.judge_max_code_bytes < 1:
            raise ConfigError("JUDGE_MAX_CODE_BYTES 必须 >= 1")
        return settings

    # --- 派生属性 ---
    @property
    def namespace(self) -> str:
        return normalize_namespace(self.nacos_namespace)

    @property
    def use_nacos(self) -> bool:
        return self.discovery_mode == "nacos"

    @property
    def rabbitmq_url(self) -> str:
        user = quote(self.rabbitmq_user, safe="")
        password = quote(self.rabbitmq_password, safe="")
        userinfo = f"{user}:{password}@" if self.rabbitmq_password else f"{user}@"
        vhost = quote(self.rabbitmq_vhost, safe="")
        return f"amqp://{userinfo}{self.rabbitmq_host}:{self.rabbitmq_port}/{vhost}"

    def loggable(self) -> dict:
        """打印配置时脱敏，绝不泄露令牌与 MQ 密码。"""
        return {
            "service_port": self.service_port,
            "discovery_mode": self.discovery_mode,
            "nacos_addr": self.nacos_addr,
            "nacos_namespace": self.namespace,
            "problem_service_url": self.problem_service_url,
            "rabbitmq": f"{self.rabbitmq_host}:{self.rabbitmq_port}{self.rabbitmq_vhost}",
            "rabbitmq_exchange": self.rabbitmq_exchange,
            "rabbitmq_queue": self.rabbitmq_queue,
            "judge_default_time_ms": self.judge_default_time_ms,
            "judge_default_memory_mb": self.judge_default_memory_mb,
            "judge_concurrency": self.judge_concurrency,
            "judge_max_code_bytes": self.judge_max_code_bytes,
            "internal_api_token": "***" if self.internal_api_token else "",
            "rabbitmq_password": "***" if self.rabbitmq_password else "",
        }
