"""统一 JSON 响应信封与错误码（docs/03-api-contract.md 第 2 节，冻结契约）。"""

from __future__ import annotations

import contextvars
import uuid
from typing import Any

from fastapi.responses import JSONResponse

# —— 冻结错误码 ——
CODE_OK = 0
CODE_BAD_REQUEST = 40001
CODE_UNAUTHORIZED = 40101
CODE_FORBIDDEN = 40301
CODE_NOT_FOUND = 40401
CODE_CONFLICT = 40901
CODE_TOO_MANY_REQUESTS = 42901
CODE_INTERNAL_ERROR = 50001
CODE_SERVICE_UNAVAILABLE = 50301
CODE_LLM_DEGRADED = 50302

# HTTP 状态码 -> 业务码（StarletteHTTPException / 通用异常兜底映射）
_HTTP_STATUS_TO_CODE = {
    400: CODE_BAD_REQUEST,
    401: CODE_UNAUTHORIZED,
    403: CODE_FORBIDDEN,
    404: CODE_NOT_FOUND,
    405: CODE_BAD_REQUEST,
    409: CODE_CONFLICT,
    422: CODE_BAD_REQUEST,
    429: CODE_TOO_MANY_REQUESTS,
    500: CODE_INTERNAL_ERROR,
    502: CODE_SERVICE_UNAVAILABLE,
    503: CODE_SERVICE_UNAVAILABLE,
    504: CODE_SERVICE_UNAVAILABLE,
}

# 链路追踪 request_id（由观测中间件写入 contextvar，异常处理器可直接读取）
request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "judge_worker_request_id", default=""
)


def new_request_id() -> str:
    return str(uuid.uuid4())


def current_request_id(fallback: str = "") -> str:
    return request_id_var.get() or fallback or new_request_id()


def envelope(
    code: int = CODE_OK,
    message: str = "ok",
    data: Any = None,
    request_id: str | None = None,
) -> dict:
    """标准信封：{"code", "message", "data", "request_id"}。"""
    return {
        "code": code,
        "message": message,
        "data": data if data is not None else {},
        "request_id": request_id or current_request_id(),
    }


def json_error(
    status_code: int,
    code: int,
    message: str,
    request_id: str | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=envelope(code=code, message=message, data=None, request_id=request_id),
    )


class ApiError(Exception):
    """业务异常：由全局异常处理器统一转换为契约 JSON 信封。"""

    def __init__(
        self,
        status_code: int,
        code: int,
        message: str,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.headers = headers or {}

    @classmethod
    def from_http_status(cls, status_code: int, message: str) -> "ApiError":
        code = _HTTP_STATUS_TO_CODE.get(status_code, CODE_INTERNAL_ERROR)
        return cls(status_code=status_code, code=code, message=message)


def code_for_http_status(status_code: int) -> int:
    return _HTTP_STATUS_TO_CODE.get(status_code, CODE_INTERNAL_ERROR)
