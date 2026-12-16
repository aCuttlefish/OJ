"""SSE（Server-Sent Events）事件编码工具。

冻结事件集（docs/03-api-contract.md 5.3 节）：
    event: tool_call   -> {"tool": "...", "args": {...}}
    event: tool_result -> {"tool": "...", "summary": "..."}
    event: token       -> {"content": "..."}
    event: done        -> {"cached": false, "mock": false}
    event: error       -> {"code": 50302, "message": "...", "degraded": true}
"""

from __future__ import annotations

import json
from typing import Any

SSE_CONTENT_TYPE = "text/event-stream"
SSE_HEADERS = {
    "Cache-Control": "no-cache",
    # 关闭 Nginx / 网关的响应缓冲，保证 token 实时到达浏览器
    "X-Accel-Buffering": "no",
}

EVENT_TOOL_CALL = "tool_call"
EVENT_TOOL_RESULT = "tool_result"
EVENT_TOKEN = "token"
EVENT_DONE = "done"
EVENT_ERROR = "error"


def sse_event(event: str, data: Any) -> str:
    """把一个事件编码成 SSE 帧；JSON 使用 ensure_ascii=False 保留中文字符。"""
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return f"event: {event}\ndata: {payload}\n\n"


def event_tool_call(tool: str, args: dict) -> dict:
    return {"event": EVENT_TOOL_CALL, "data": {"tool": tool, "args": args}}


def event_tool_result(tool: str, summary: str) -> dict:
    return {"event": EVENT_TOOL_RESULT, "data": {"tool": tool, "summary": summary}}


def event_token(content: str) -> dict:
    return {"event": EVENT_TOKEN, "data": {"content": content}}


def event_done(cached: bool, mock: bool) -> dict:
    return {"event": EVENT_DONE, "data": {"cached": bool(cached), "mock": bool(mock)}}


def event_error(code: int, message: str, degraded: bool = True) -> dict:
    return {"event": EVENT_ERROR, "data": {"code": code, "message": message, "degraded": degraded}}
