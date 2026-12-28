"""服务配置：全部来自环境变量，与仓库 `.env.example` 严格对齐。

设计约束（见 docs/03-api-contract.md）：
- 进程内部固定监听 ``SERVICE_PORT``（默认 8082），绝不读取 ``AI_AGENT_SERVICE_PORT`` 这类宿主机映射变量。
- ``DISCOVERY_MODE`` 只支持 ``nacos`` / ``static``。
- ``NACOS_NAMESPACE`` 若被误填成 ``"public"``，必须规范化为 ``""``（Nacos 2.x 默认命名空间的真实 id 是空串）。
"""

from __future__ import annotations

import os
from dataclasses import dataclass

# —— 协议常量（与 docs/03-api-contract.md 对齐，不通过环境变量改写）——
SERVICE_NAME = "ai-agent"
DEFAULT_SERVICE_PORT = 8082

# 本地模型诊断结果缓存（契约第 8 节：oj:ai:cache:{sha256}，TTL 3600s）
AI_CACHE_PREFIX = "oj:ai:cache:"
AI_CACHE_TTL_SECONDS = 3600

# 跨服务 HTTP 超时（problem 5s / dry-run 20s）
PROBLEM_TIMEOUT_SECONDS = 5.0
JUDGE_TIMEOUT_SECONDS = 20.0

# 工具调用最大轮次，防止模型死循环
DEFAULT_MAX_TOOL_ROUNDS = 4
DEFAULT_MAX_DRY_RUN_CALLS = 2
DEFAULT_LLM_MAX_TOKENS = 2048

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
    judge_service_url: str = "http://judge-worker:8083"

    # --- 内部接口鉴权 ---
    internal_api_token: str = ""

    # --- Redis ---
    redis_host: str = "redis"
    redis_port: int = 6379
    redis_password: str = ""
    redis_db: int = 0

    # --- LLM ---
    llm_default_provider: str = "deepseek"
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_api_key: str = ""
    llm_model: str = "deepseek-chat"
    qwen_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    qwen_api_key: str = ""
    qwen_model: str = "qwen-plus"
    llm_timeout_seconds: float = 25.0
    llm_max_tokens: int = DEFAULT_LLM_MAX_TOKENS
    llm_mock_mode: bool = True
    max_tool_rounds: int = DEFAULT_MAX_TOOL_ROUNDS
    max_dry_run_calls: int = DEFAULT_MAX_DRY_RUN_CALLS

    # --- Nacos 动态配置 ---
    nacos_config_data_id: str = "ai-agent-llm.json"
    nacos_config_poll_seconds: float = 5.0

    # --- 缓存 ---
    ai_cache_enabled: bool = True

    @classmethod
    def from_env(cls) -> "Settings":
        """从进程环境变量读取配置（进程启动时调用一次）。"""
        settings = cls(
            service_name=SERVICE_NAME,
            service_port=_int("SERVICE_PORT", DEFAULT_SERVICE_PORT),
            log_level=_str("LOG_LEVEL", "INFO").upper(),
            discovery_mode=_str("DISCOVERY_MODE", "static").lower(),
            nacos_addr=strip_http_scheme(_str("NACOS_ADDR", "nacos:8848")),
            nacos_namespace=normalize_namespace(_str("NACOS_NAMESPACE", "")),
            nacos_group=_str("NACOS_GROUP", "DEFAULT_GROUP"),
            register_ip=_str("REGISTER_IP", ""),
            nacos_deregister_on_exit=_bool("NACOS_DEREGISTER_ON_EXIT", True),
            problem_service_url=_url("PROBLEM_SERVICE_URL", "http://problem-submission:8081"),
            judge_service_url=_url("JUDGE_SERVICE_URL", "http://judge-worker:8083"),
            internal_api_token=_str("INTERNAL_API_TOKEN", ""),
            redis_host=_str("REDIS_HOST", "redis"),
            redis_port=_int("REDIS_PORT", 6379),
            redis_password=_str("REDIS_PASSWORD", ""),
            redis_db=_int("REDIS_DB", 0),
            llm_default_provider=_str("LLM_DEFAULT_PROVIDER", "deepseek").lower() or "deepseek",
            llm_base_url=_str("LLM_BASE_URL", "https://api.deepseek.com/v1"),
            llm_api_key=_str("LLM_API_KEY", ""),
            llm_model=_str("LLM_MODEL", "deepseek-chat"),
            qwen_base_url=_str("QWEN_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"),
            qwen_api_key=_str("QWEN_API_KEY", "") or _str("Qwen_API_KEY", ""),
            qwen_model=_str("QWEN_MODEL", "qwen-plus"),
            llm_timeout_seconds=_float("LLM_TIMEOUT_SECONDS", 25.0),
            llm_max_tokens=_int("LLM_MAX_TOKENS", DEFAULT_LLM_MAX_TOKENS),
            llm_mock_mode=_bool("LLM_MOCK_MODE", False),
            max_tool_rounds=_int("AI_MAX_TOOL_ROUNDS", DEFAULT_MAX_TOOL_ROUNDS),
            max_dry_run_calls=_int("AI_MAX_DRY_RUN_CALLS", DEFAULT_MAX_DRY_RUN_CALLS),
            nacos_config_data_id=_str("NACOS_CONFIG_DATA_ID", "ai-agent-llm.json"),
            nacos_config_poll_seconds=max(1.0, _float("NACOS_CONFIG_POLL_SECONDS", 5.0)),
            ai_cache_enabled=_bool("AI_CACHE_ENABLED", True),
        )
        if settings.discovery_mode not in {"nacos", "static"}:
            raise ConfigError(
                f"DISCOVERY_MODE 只能是 nacos 或 static，当前值：{settings.discovery_mode!r}"
            )
        return settings

    # --- 派生属性 ---
    @property
    def namespace(self) -> str:
        return normalize_namespace(self.nacos_namespace)

    @property
    def use_nacos(self) -> bool:
        return self.discovery_mode == "nacos"

    @property
    def redis_url(self) -> str:
        auth = f":{self.redis_password}@" if self.redis_password else ""
        return f"redis://{auth}{self.redis_host}:{self.redis_port}/{self.redis_db}"

    def loggable(self) -> dict:
        """打印配置时脱敏，绝不泄露令牌与 API Key。"""
        return {
            "service_port": self.service_port,
            "discovery_mode": self.discovery_mode,
            "nacos_addr": self.nacos_addr,
            "nacos_namespace": self.namespace,
            "problem_service_url": self.problem_service_url,
            "judge_service_url": self.judge_service_url,
            "redis": f"{self.redis_host}:{self.redis_port}/{self.redis_db}",
            "llm_mock_mode": self.llm_mock_mode,
            "llm_default_provider": self.llm_default_provider,
            "llm_model": self.llm_model,
            "qwen_model": self.qwen_model,
            "llm_timeout_seconds": self.llm_timeout_seconds,
            "llm_max_tokens": self.llm_max_tokens,
            "max_dry_run_calls": self.max_dry_run_calls,
            "nacos_config_data_id": self.nacos_config_data_id,
            "internal_api_token": "***" if self.internal_api_token else "",
            "llm_api_key": "***" if self.llm_api_key else "",
            "qwen_api_key": "***" if self.qwen_api_key else "",
        }
