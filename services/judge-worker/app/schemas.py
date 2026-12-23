"""请求体模型（契约 docs/03 第 6.2 节 dry-run 接口）。"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

from .config import SUPPORTED_LANGUAGES


class DryRunRequest(BaseModel):
    """``POST /internal/v1/judge/dry-run`` 请求体。

    - ``language``：严格小写枚举 ``python`` / ``cpp``；
    - ``code``：非空字符串，字节长度上限由 ``JUDGE_MAX_CODE_BYTES`` 在路由层校验；
    - ``stdin``：可选，默认空字符串；
    - ``expected_output``：可选，未传 / ``None`` / ``""`` 均表示跳过输出比对；
    - ``time_limit_ms`` / ``memory_limit_mb``：可选，缺省沿用环境变量默认值。
    """

    model_config = ConfigDict(extra="ignore")

    language: str
    code: str
    stdin: str = ""
    expected_output: Optional[str] = None
    time_limit_ms: Optional[StrictInt] = Field(default=None, ge=1, le=60000)
    memory_limit_mb: Optional[StrictInt] = Field(default=None, ge=1, le=2048)

    @field_validator("language")
    @classmethod
    def _validate_language(cls, value: str) -> str:
        if value not in SUPPORTED_LANGUAGES:
            raise ValueError("language 仅支持 python / cpp")
        return value

    @field_validator("stdin", mode="before")
    @classmethod
    def _stdin_none_to_empty(cls, value):
        return "" if value is None else value
