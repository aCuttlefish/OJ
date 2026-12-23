"""Locust 压测脚本（对应 docs/04-evaluation-plan.md 实验一 / 实验二）。

覆盖两类负载：
1. ``ProblemReadUser`` —— 题库读取缓存对比（配合 problem-submission 的 CACHE_ENABLED=false|true）；
2. ``SubmissionUser`` —— 并发提交代码，测「异步削峰提交延迟」与「judge-worker 1/2/4 副本判题吞吐」。

典型用法（在仓库根目录执行；host 用 --host 或 OJ_BASE_URL 指定网关地址）：

  # 实验一：无缓存 / 有缓存各跑一次（先改 .env 的 CACHE_ENABLED 并重启 problem-submission）
  locust -f deploy/locust/locustfile.py ProblemReadUser --headless -u 50 -r 50 -t 30s \\
         --host http://127.0.0.1:8080

  # 实验二：60 个虚拟用户各提交 1 份（先 --scale judge-worker=1 / 2 / 4 分别执行）
  LOCUST_ACCOUNTS="student1:Student@2026" \\
  LOCUST_SUBMIT_ONCE=true LOCUST_RESULT_CSV=exp2_1replica.csv \\
  locust -f deploy/locust/locustfile.py SubmissionUser --headless -u 60 -r 60 -t 120s \\
         --host http://127.0.0.1:8080

环境变量说明：
- ``LOCUST_ACCOUNTS``：逗号分隔的 ``用户名:密码`` 账号池（默认 ``student1:Student@2026``）。
  网关对单用户提交限流 ``RATE_LIMIT_SUBMIT_PER_MIN``（默认 20 次/分），一次并发 60 份请提供
  多个账号（如 ``student1:Student@2026,student2:Student@2026,...``）或在 .env 临时调高限流值；
- ``LOCUST_PROBLEM_ID``：提交的题目 ID（默认 5 = 区间质数统计）；
- ``LOCUST_LANGUAGE``：``python``（默认）或 ``cpp``；
- ``LOCUST_CODE`` / ``LOCUST_CODE_FILE``：提交代码；默认执行 ``time.sleep(0.3)`` 后输出错误答案，
  使每个任务稳定耗时约 0.3s 并以 WA 结束（便于横向对比 1/2/4 副本的吞吐量）；
- ``LOCUST_SUBMIT_ONCE``：``true``（默认）每个虚拟用户只提交 1 份并轮询到终态，方便精确统计
  「60 份任务全部判完总耗时」；设为 ``false`` 则循环持续提交压满载；
- ``LOCUST_RESULT_CSV``：逐份提交的结果明细（提交耗时、终态、首尾时间戳），用于离线计算吞吐量；
- ``LOCUST_POLL_INTERVAL`` / ``LOCUST_POLL_TIMEOUT``：轮询终态的间隔与超时（默认 0.2s / 30s）。
"""

from __future__ import annotations

import csv
import logging
import os
import threading
import time
import uuid

from locust import HttpUser, constant, task

logger = logging.getLogger("locust.oj")

TERMINAL_STATUSES = {"AC", "WA", "TLE", "RE", "CE", "SE"}

DEFAULT_BASE_URL = os.getenv("OJ_BASE_URL", "http://127.0.0.1:8080")
DEFAULT_CODE = 'import time\ntime.sleep(0.3)\nprint("wrong")\n'
DEFAULT_CPP_CODE = (
    "#include <thread>\n#include <chrono>\n#include <iostream>\n"
    "int main(){std::this_thread::sleep_for(std::chrono::milliseconds(300));"
    "std::cout << \"wrong\" << std::endl; return 0;}\n"
)


def _parse_accounts(raw: str) -> list[tuple[str, str]]:
    accounts: list[tuple[str, str]] = []
    for chunk in (raw or "").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        if ":" in chunk:
            username, password = chunk.split(":", 1)
            accounts.append((username.strip(), password))
        else:
            accounts.append((chunk, ""))
    return accounts or [("student1", "Student@2026")]


ACCOUNTS = _parse_accounts(os.getenv("LOCUST_ACCOUNTS", "student1:Student@2026"))
_ACCOUNT_LOCK = threading.Lock()
_ACCOUNT_NEXT = 0


def _next_account() -> tuple[str, str]:
    """多账号轮询分配（线程安全），让并发虚拟用户分摊单用户限流窗口。"""
    global _ACCOUNT_NEXT
    with _ACCOUNT_LOCK:
        account = ACCOUNTS[_ACCOUNT_NEXT % len(ACCOUNTS)]
        _ACCOUNT_NEXT += 1
        return account


class ProblemReadUser(HttpUser):
    """实验一：题库读取缓存对比（GET /api/v1/problems/:id，免鉴权）。"""

    host = DEFAULT_BASE_URL
    wait_time = constant(0)

    def on_start(self) -> None:
        self.problem_id = os.getenv("LOCUST_PROBLEM_ID", "1")

    @task
    def read_problem(self) -> None:
        self.client.get(
            f"/api/v1/problems/{self.problem_id}",
            name="/api/v1/problems/:id",
        )


class SubmissionUser(HttpUser):
    """实验二：登录后并发提交代码，并轮询提交详情直到终态。"""

    host = DEFAULT_BASE_URL
    wait_time = constant(float(os.getenv("LOCUST_WAIT_SECONDS", "0.5")))

    def on_start(self) -> None:
        self.username, self.password = _next_account()
        self.problem_id = int(os.getenv("LOCUST_PROBLEM_ID", "5"))
        self.language = os.getenv("LOCUST_LANGUAGE", "python").strip().lower()
        code_file = os.getenv("LOCUST_CODE_FILE", "").strip()
        if code_file:
            with open(code_file, "r", encoding="utf-8") as handle:
                self.code = handle.read()
        elif self.language == "cpp":
            self.code = os.getenv("LOCUST_CODE") or DEFAULT_CPP_CODE
        else:
            self.code = os.getenv("LOCUST_CODE") or DEFAULT_CODE
        self.submit_once = os.getenv("LOCUST_SUBMIT_ONCE", "true").strip().lower() in {
            "1", "true", "yes", "on",
        }
        self.poll_interval = float(os.getenv("LOCUST_POLL_INTERVAL", "0.2"))
        self.poll_timeout = float(os.getenv("LOCUST_POLL_TIMEOUT", "30"))
        self._submitted = False
        self._csv_lock = threading.Lock()
        self._result_csv = os.getenv("LOCUST_RESULT_CSV", "locust_submissions.csv")
        self.token = ""
        self._login()

    def _login(self) -> None:
        with self.client.post(
            "/api/v1/auth/login",
            json={"username": self.username, "password": self.password},
            name="/api/v1/auth/login",
            catch_response=True,
        ) as response:
            if response.status_code != 200:
                response.failure(f"login failed HTTP {response.status_code}: {response.text[:200]}")
                self.token = ""
                return
            try:
                payload = response.json()
                self.token = payload["data"]["token"]
                response.success()
            except Exception as exc:  # noqa: BLE001
                response.failure(f"login response invalid: {exc}")
                self.token = ""

    def _headers(self, extra: dict | None = None) -> dict:
        headers = {"Authorization": f"Bearer {self.token}"}
        if extra:
            headers.update(extra)
        return headers

    def _record(self, row: dict) -> None:
        if not self._result_csv:
            return
        fields = [
            "account", "submission_id", "submit_ms", "final_status",
            "submit_started_ts", "terminal_ts", "total_ms",
        ]
        with self._csv_lock:
            try:
                need_header = not os.path.exists(self._result_csv) or os.path.getsize(self._result_csv) == 0
                with open(self._result_csv, "a", newline="", encoding="utf-8") as handle:
                    writer = csv.DictWriter(handle, fieldnames=fields)
                    if need_header:
                        writer.writeheader()
                    writer.writerow(row)
            except OSError as exc:
                logger.warning("write result csv failed: %s", exc)

    @task
    def submit_flow(self) -> None:
        if self.submit_once and self._submitted:
            return
        if not self.token:
            self._login()
            if not self.token:
                return
        self._submitted = True

        payload = {
            "problem_id": self.problem_id,
            "language": self.language,
            "code": self.code,
        }
        headers = self._headers({"Idempotency-Key": uuid.uuid4().hex})
        started = time.time()
        submission_id = None
        with self.client.post(
            "/api/v1/submissions",
            json=payload,
            headers=headers,
            name="/api/v1/submissions",
            catch_response=True,
        ) as response:
            submit_end = time.time()
            if response.status_code not in (200, 201, 202):
                response.failure(
                    f"submit failed HTTP {response.status_code}: {response.text[:200]}"
                )
                self._record(
                    {
                        "account": self.username,
                        "submission_id": "",
                        "submit_ms": round((submit_end - started) * 1000, 1),
                        "final_status": f"HTTP_{response.status_code}",
                        "submit_started_ts": f"{started:.3f}",
                        "terminal_ts": f"{submit_end:.3f}",
                        "total_ms": round((submit_end - started) * 1000, 1),
                    }
                )
                return
            body = response.json()
            submission_id = body.get("data", {}).get("submission_id")
            response.success()

        submit_ms = round((submit_end - started) * 1000, 1)
        status = "UNKNOWN"
        deadline = time.time() + self.poll_timeout
        while time.time() < deadline:
            time.sleep(self.poll_interval)
            with self.client.get(
                f"/api/v1/submissions/{submission_id}",
                headers=self._headers(),
                name="/api/v1/submissions/:id",
                catch_response=True,
            ) as poll:
                if poll.status_code != 200:
                    poll.failure(f"poll failed HTTP {poll.status_code}")
                    continue
                try:
                    status = poll.json().get("data", {}).get("status", "UNKNOWN")
                except Exception as exc:  # noqa: BLE001
                    poll.failure(f"poll response invalid: {exc}")
                    continue
                poll.success()
            if status in TERMINAL_STATUSES:
                break
        terminal_ts = time.time()
        self._record(
            {
                "account": self.username,
                "submission_id": submission_id,
                "submit_ms": submit_ms,
                "final_status": status,
                "submit_started_ts": f"{started:.3f}",
                "terminal_ts": f"{terminal_ts:.3f}",
                "total_ms": round((terminal_ts - started) * 1000, 1),
            }
        )
        if not self.submit_once:
            self._submitted = False
