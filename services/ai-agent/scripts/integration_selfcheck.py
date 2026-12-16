#!/usr/bin/env python3
"""AI Agent 联调自检：健康、指标、首次诊断、缓存复用与降级语义。

正常/Mock 模式示例：
    python scripts/integration_selfcheck.py --submission-id 1001 --user-id 2

真实模式配置为不可用 LLM 后，验证 50302 降级且不缓存：
    python scripts/integration_selfcheck.py --submission-id 1001 --user-id 2 --expect-degraded

脚本直连 ai-agent，因此目标地址必须能从脚本所在环境访问；在 Docker 网络内可传
``--agent-url http://ai-agent:8082``，本地映射端口时可使用默认地址。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class CheckFailed(RuntimeError):
    """联调断言失败。"""


@dataclass(frozen=True)
class HttpResult:
    status: int
    content_type: str
    body: bytes

    def json(self) -> dict[str, Any]:
        try:
            value = json.loads(self.body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise CheckFailed(f"响应不是合法 JSON：{self.body[:300]!r}") from exc
        if not isinstance(value, dict):
            raise CheckFailed(f"JSON 顶层应为对象，实际为 {type(value).__name__}")
        return value


def request(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    payload: dict[str, Any] | None = None,
    timeout: float,
) -> HttpResult:
    body = None
    request_headers = dict(headers or {})
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request_headers["Content-Type"] = "application/json"
    req = Request(url, data=body, headers=request_headers, method=method)
    try:
        with urlopen(req, timeout=timeout) as response:
            return HttpResult(
                status=response.status,
                content_type=response.headers.get("Content-Type", ""),
                body=response.read(),
            )
    except HTTPError as exc:
        response_body = exc.read()
        raise CheckFailed(
            f"{method} {url} 返回 HTTP {exc.code}：{response_body[:500].decode('utf-8', 'replace')}"
        ) from exc
    except URLError as exc:
        raise CheckFailed(f"{method} {url} 无法连接：{exc.reason}") from exc


def require(condition: bool, message: str) -> None:
    if not condition:
        raise CheckFailed(message)


def check_health(agent_url: str, timeout: float) -> None:
    result = request("GET", f"{agent_url}/health", timeout=timeout)
    require(result.status == 200, f"/health 期望 HTTP 200，实际 {result.status}")
    body = result.json()
    require(body.get("service") == "ai-agent", f"/health service 异常：{body!r}")
    require(body.get("status") in {"ok", "degraded"}, f"/health status 异常：{body!r}")
    print(f"[ok] health: status={body['status']} dependencies={body.get('dependencies', {})}")


def check_metrics(agent_url: str, timeout: float) -> None:
    result = request("GET", f"{agent_url}/metrics", timeout=timeout)
    require(result.status == 200, f"/metrics 期望 HTTP 200，实际 {result.status}")
    text = result.body.decode("utf-8", "replace")
    required = (
        "http_requests_total",
        "http_request_duration_seconds",
        "ai_diagnose_requests_total",
        "ai_cache_hits_total",
        "ai_llm_request_duration_seconds",
        "ai_llm_degraded_total",
    )
    missing = [name for name in required if name not in text]
    require(not missing, f"/metrics 缺少指标：{', '.join(missing)}")
    print("[ok] metrics: required series found")


def diagnose(
    agent_url: str,
    submission_id: int,
    user_id: int,
    user_role: str,
    question: str,
    timeout: float,
) -> dict[str, Any]:
    headers = {
        "X-User-Id": str(user_id),
        "X-User-Role": user_role,
        "X-Request-Id": str(uuid.uuid4()),
    }
    result = request(
        "POST",
        f"{agent_url}/api/v1/ai/diagnose",
        headers=headers,
        payload={
            "submission_id": submission_id,
            "user_question": question,
            "stream": False,
        },
        timeout=timeout,
    )
    require(result.status == 200, f"诊断接口期望 HTTP 200，实际 {result.status}")
    return result.json()


def check_normal(args: argparse.Namespace, question: str) -> None:
    first = diagnose(
        args.agent_url,
        args.submission_id,
        args.user_id,
        args.user_role,
        question,
        args.timeout,
    )
    first_data = first.get("data") or {}
    require(first.get("code") == 0, f"首次诊断业务码异常：{first!r}")
    require(first_data.get("cached") is False, f"唯一问题首次请求不应命中缓存：{first!r}")
    require(bool(first_data.get("analysis")), f"首次诊断缺少 analysis：{first!r}")
    print(
        "[ok] first diagnose: "
        f"cached=false mock={bool(first_data.get('mock'))} trace={len(first_data.get('tool_trace') or [])}"
    )

    second = diagnose(
        args.agent_url,
        args.submission_id,
        args.user_id,
        args.user_role,
        question,
        args.timeout,
    )
    second_data = second.get("data") or {}
    require(second.get("code") == 0, f"二次诊断业务码异常：{second!r}")
    require(second_data.get("cached") is True, f"二次请求未命中终态缓存：{second!r}")
    print("[ok] second diagnose: cached=true, LLM/dry-run skipped")


def check_degraded(args: argparse.Namespace, question: str) -> None:
    for attempt in (1, 2):
        body = diagnose(
            args.agent_url,
            args.submission_id,
            args.user_id,
            args.user_role,
            question,
            args.timeout,
        )
        data = body.get("data") or {}
        require(body.get("code") == 50302, f"第 {attempt} 次请求未返回 50302：{body!r}")
        require(data.get("degraded") is True, f"第 {attempt} 次请求缺少 degraded=true：{body!r}")
        require(data.get("cached") is False, f"降级结果不应写入/命中缓存：{body!r}")
        require(bool(data.get("analysis")), f"降级结果缺少规则分析：{body!r}")
    print("[ok] degraded diagnose: HTTP 200/code 50302, repeated request remained uncached")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--agent-url",
        default=os.getenv("AI_AGENT_URL", "http://127.0.0.1:8082"),
        help="可直接访问的 ai-agent 根地址",
    )
    parser.add_argument(
        "--submission-id",
        type=int,
        default=int(os.getenv("SUBMISSION_ID", "0")),
        help="已存在且属于指定用户的提交 ID（也可设 SUBMISSION_ID）",
    )
    parser.add_argument("--user-id", type=int, default=int(os.getenv("USER_ID", "2")))
    parser.add_argument("--user-role", choices=("user", "admin"), default="user")
    parser.add_argument("--timeout", type=float, default=45.0)
    parser.add_argument(
        "--expect-degraded",
        action="store_true",
        help="断言真实 LLM 不可用时的 HTTP 200/code 50302，并验证降级结果不缓存",
    )
    args = parser.parse_args()
    if args.submission_id <= 0:
        parser.error("--submission-id 必须是正整数")
    if args.user_id <= 0:
        parser.error("--user-id 必须是正整数")
    args.agent_url = args.agent_url.rstrip("/")
    return args


def main() -> int:
    args = parse_args()
    question = f"integration-selfcheck-{uuid.uuid4()}"
    try:
        check_health(args.agent_url, args.timeout)
        check_metrics(args.agent_url, args.timeout)
        if args.expect_degraded:
            check_degraded(args, question)
        else:
            check_normal(args, question)
    except CheckFailed as exc:
        print(f"[failed] {exc}", file=sys.stderr)
        return 1
    print("[passed] ai-agent integration self-check")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
