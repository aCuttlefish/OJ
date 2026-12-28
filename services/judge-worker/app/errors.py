"""全局异常处理器：保证所有非流式错误都返回契约 JSON 信封（绝不吐 FastAPI 默认 422）。

错误处理约束：
- ``RequestValidationError`` → HTTP 400 + ``code: 40001``
- ``StarletteHTTPException`` 与通用 ``Exception`` 同样包成信封
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .envelope import (
    CODE_BAD_REQUEST,
    CODE_INTERNAL_ERROR,
    ApiError,
    code_for_http_status,
    json_error,
    new_request_id,
    request_id_var,
)

logger = logging.getLogger("judge_worker.errors")


def _request_id(request: Request) -> str:
    state_value = getattr(request.state, "request_id", "") or ""
    if state_value:
        return state_value
    returned = request_id_var.get() or ""
    if returned:
        return returned
    header_value = request.headers.get("X-Request-Id") or ""
    return header_value or new_request_id()


def _describe_validation_error(exc: RequestValidationError) -> str:
    parts: list[str] = []
    for error in exc.errors()[:5]:
        location = ".".join(str(item) for item in error.get("loc", ()) if item != "body")
        message = error.get("msg", "invalid value")
        parts.append(f"{location or 'body'}: {message}")
    return "; ".join(parts) or "请求参数不合法"


def install_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _handle_api_error(request: Request, exc: ApiError) -> JSONResponse:
        logger.info(
            "api_error path=%s code=%s message=%s request_id=%s",
            request.url.path,
            exc.code,
            exc.message,
            _request_id(request),
        )
        response = json_error(exc.status_code, exc.code, exc.message, _request_id(request))
        for key, value in (exc.headers or {}).items():
            response.headers[key] = value
        return response

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        message = _describe_validation_error(exc)
        logger.info(
            "validation_error path=%s message=%s request_id=%s",
            request.url.path,
            message,
            _request_id(request),
        )
        # 契约：FastAPI 参数校验失败必须返回 HTTP 400 + 40001，而不是默认的 422
        return json_error(400, CODE_BAD_REQUEST, f"参数校验失败：{message}", _request_id(request))

    @app.exception_handler(StarletteHTTPException)
    async def _handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        status_code = exc.status_code
        detail = exc.detail if isinstance(exc.detail, str) and exc.detail else "请求失败"
        response = json_error(
            status_code,
            code_for_http_status(status_code),
            detail,
            _request_id(request),
        )
        if getattr(exc, "headers", None):
            for key, value in exc.headers.items():
                response.headers.setdefault(key, value)
        return response

    @app.exception_handler(Exception)
    async def _handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        logger.exception(
            "unhandled_error path=%s request_id=%s err=%s",
            request.url.path,
            _request_id(request),
            exc,
        )
        return json_error(500, CODE_INTERNAL_ERROR, "服务内部错误", _request_id(request))
