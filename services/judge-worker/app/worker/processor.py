"""判题任务处理器：MQ 消息 → 状态机回写（JUDGING → 终态）→ 沙箱判题。

完整状态机（docs/03-api-contract.md 6.1 / 7）：
1. 收到 MQ 消息后，先 ``PUT /internal/v1/submissions/{id}/status`` 仅传 ``{"status": "JUDGING"}``；
2. ``GET /internal/v1/problems/{pid}/testcases`` 拉取隐藏测试用例与题目限制；
3. 调沙箱判题；
4. ``PUT /internal/v1/submissions/{id}/status`` 回写终态（回写异常时短间隔重试 2~3 次）；
5. 返回 ACK / RETRY，由 Consumer 决定 basic_ack / basic_nack。
"""

from __future__ import annotations

import logging
import time
from enum import Enum
from typing import Any, Callable, Optional

from ..config import (
    STATUS_JUDGING,
    STATUS_SE,
    SUPPORTED_LANGUAGES,
    Settings,
)
from ..sandbox.runner import JudgeResult, Sandbox

logger = logging.getLogger("judge_worker.processor")

WRITE_ATTEMPTS = 3
RETRY_DELAYS_SECONDS = (0.2, 0.4)


class ProcessOutcome(str, Enum):
    ACK = "ack"      # 已处理完毕（含格式非法消息主动丢弃），允许 basic_ack
    RETRY = "retry"  # 回写/依赖临时失败，建议 basic_nack 重投一次


class Processor:
    """串起 problem-submission 客户端与判题沙箱的判题状态机。"""

    def __init__(
        self,
        settings: Settings,
        problem_client,
        sandbox: Sandbox,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.settings = settings
        self.problem_client = problem_client
        self.sandbox = sandbox
        self._sleep = sleep

    # ------------------------------------------------------------------ #
    # 对外入口
    # ------------------------------------------------------------------ #
    def process(self, task: Any) -> ProcessOutcome:
        parsed = self._parse_task(task)
        if parsed is None:
            logger.warning("丢弃非法判题消息：%r", str(task)[:200])
            return ProcessOutcome.ACK
        submission_id, problem_id, language, code, msg_time, msg_mem = parsed

        # 1) 先将状态置为 JUDGING（仅传 status，避免覆盖已有 total_cases）
        if not self._update_status_with_retry(submission_id, {"status": STATUS_JUDGING}):
            logger.error("回写 JUDGING 失败 submission_id=%s（交给 Consumer 重投）", submission_id)
            return ProcessOutcome.RETRY

        # 2) 拉取隐藏测试用例与题目限制（短间隔重试）
        data = self._fetch_testcases_with_retry(problem_id)
        if data is None:
            result = JudgeResult(
                STATUS_SE, 0, 0, 0, 0,
                "获取测试用例失败：problem-submission 不可用或返回异常", None,
            )
            return self._finish(submission_id, result)

        test_cases = data.get("test_cases")
        if not isinstance(test_cases, list):
            test_cases = []
        time_limit_ms = self._pick_limit(
            data.get("time_limit_ms"), msg_time, self.settings.judge_default_time_ms
        )
        memory_limit_mb = self._pick_limit(
            data.get("memory_limit_mb"), msg_mem, self.settings.judge_default_memory_mb
        )

        # 3) 沙箱判题（内部已兜底返回 SE，不抛异常）
        try:
            result = self.sandbox.evaluate(
                language, code, test_cases, time_limit_ms, memory_limit_mb
            )
        except Exception as exc:  # pragma: no cover - 沙箱已兜底，这里再保险一次
            logger.exception("沙箱执行异常 submission_id=%s err=%s", submission_id, exc)
            result = JudgeResult(
                STATUS_SE, 0, len(test_cases), 0, 0, f"沙箱内部错误：{exc}", None
            )

        # 4) 回写终态
        return self._finish(submission_id, result)

    # ------------------------------------------------------------------ #
    # 内部辅助
    # ------------------------------------------------------------------ #
    def _parse_task(self, task: Any) -> Optional[tuple[int, int, str, str, Optional[int], Optional[int]]]:
        if not isinstance(task, dict):
            return None
        try:
            submission_id = int(task.get("submission_id"))
            problem_id = int(task.get("problem_id"))
        except (TypeError, ValueError):
            return None
        if submission_id <= 0 or problem_id <= 0:
            return None
        language = task.get("language")
        code = task.get("code")
        if language not in SUPPORTED_LANGUAGES:
            return None
        if not isinstance(code, str) or not code.strip():
            return None
        if len(code.encode("utf-8", "replace")) > self.settings.judge_max_code_bytes:
            return None
        msg_time = self._as_positive_int(task.get("time_limit_ms"))
        msg_mem = self._as_positive_int(task.get("memory_limit_mb"))
        return submission_id, problem_id, language, code, msg_time, msg_mem

    @staticmethod
    def _as_positive_int(value: Any) -> Optional[int]:
        if isinstance(value, bool) or value is None:
            return None
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            return None
        return parsed if parsed > 0 else None

    def _pick_limit(self, *candidates: Any) -> int:
        for candidate in candidates:
            value = self._as_positive_int(candidate)
            if value is not None:
                return value
        return self.settings.judge_default_time_ms

    def _fetch_testcases_with_retry(self, problem_id: int) -> Optional[dict]:
        for attempt in range(1, WRITE_ATTEMPTS + 1):
            try:
                return self.problem_client.fetch_testcases(problem_id)
            except Exception as exc:
                logger.warning(
                    "拉取测试用例失败 problem_id=%s attempt=%s/%s err=%s",
                    problem_id, attempt, WRITE_ATTEMPTS, exc,
                )
                if attempt < WRITE_ATTEMPTS:
                    self._sleep(RETRY_DELAYS_SECONDS[min(attempt - 1, len(RETRY_DELAYS_SECONDS) - 1)])
        return None

    def _update_status_with_retry(self, submission_id: int, payload: dict) -> bool:
        for attempt in range(1, WRITE_ATTEMPTS + 1):
            try:
                self.problem_client.update_status(submission_id, payload)
                return True
            except Exception as exc:
                logger.warning(
                    "回写判题状态失败 submission_id=%s status=%s attempt=%s/%s err=%s",
                    submission_id, payload.get("status"), attempt, WRITE_ATTEMPTS, exc,
                )
                if attempt < WRITE_ATTEMPTS:
                    self._sleep(RETRY_DELAYS_SECONDS[min(attempt - 1, len(RETRY_DELAYS_SECONDS) - 1)])
        return False

    def _finish(self, submission_id: int, result: JudgeResult) -> ProcessOutcome:
        payload = result.to_status_payload()
        if self._update_status_with_retry(submission_id, payload):
            logger.info(
                "判题完成 submission_id=%s status=%s passed=%s/%s time_ms=%s memory_kb=%s",
                submission_id, result.status, result.passed_cases, result.total_cases,
                result.time_ms, result.memory_kb,
            )
            return ProcessOutcome.ACK
        logger.error("回写终态失败 submission_id=%s status=%s（交给 Consumer 重投）", submission_id, result.status)
        return ProcessOutcome.RETRY
