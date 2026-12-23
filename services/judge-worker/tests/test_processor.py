"""MQ 判题状态机测试：Processor 与假 problem 客户端 / 假沙箱。"""

from __future__ import annotations

from conftest import make_settings

from app.config import (
    STATUS_AC,
    STATUS_CE,
    STATUS_SE,
    STATUS_TLE,
    STATUS_WA,
)
from app.sandbox.runner import JudgeResult
from app.worker.processor import ProcessOutcome, Processor

TESTCASES_DATA = {
    "problem_id": 1,
    "time_limit_ms": 1000,
    "memory_limit_mb": 128,
    "test_cases": [
        {"input": "1 2\n", "output": "3\n"},
        {"input": "3 4\n", "output": "7\n"},
    ],
}


def make_task(**overrides):
    task = {
        "submission_id": 1001,
        "problem_id": 1,
        "user_id": 2,
        "language": "python",
        "code": "print(1)\n",
        "time_limit_ms": 2000,
        "memory_limit_mb": 256,
        "created_at": "2026-12-14T12:00:00Z",
    }
    task.update(overrides)
    return task


class FakeProblemClient:
    def __init__(self, testcases=None, fetch_errors=None, status_errors=None):
        self.testcases = testcases if testcases is not None else TESTCASES_DATA
        self.fetch_calls: list[int] = []
        self.status_calls: list[tuple[int, dict]] = []
        self._fetch_errors = list(fetch_errors or [])
        self._status_errors = list(status_errors or [])

    def fetch_testcases(self, problem_id):
        self.fetch_calls.append(problem_id)
        if self._fetch_errors:
            error = self._fetch_errors.pop(0)
            if error is not None:
                raise error
        return self.testcases

    def update_status(self, submission_id, payload):
        self.status_calls.append((submission_id, payload))
        if self._status_errors:
            error = self._status_errors.pop(0)
            if error is not None:
                raise error


class FakeSandbox:
    def __init__(self, result=None, error=None):
        self.result = result or JudgeResult(STATUS_AC, 2, 2, 30, 12000, "", None)
        self.error = error
        self.calls: list[dict] = []

    def evaluate(self, language, code, test_cases, time_limit_ms, memory_limit_mb):
        self.calls.append(
            {
                "language": language,
                "code": code,
                "test_cases": test_cases,
                "time_limit_ms": time_limit_ms,
                "memory_limit_mb": memory_limit_mb,
            }
        )
        if self.error is not None:
            raise self.error
        return self.result


def make_processor(settings=None, **client_kwargs):
    settings = settings or make_settings()
    client = FakeProblemClient(**client_kwargs)
    sandbox = FakeSandbox()
    processor = Processor(settings, client, sandbox, sleep=lambda _: None)
    return processor, client, sandbox


def test_ac_flow_writes_judging_then_terminal_and_uses_problem_limits():
    processor, client, sandbox = make_processor()
    outcome = processor.process(make_task())
    assert outcome == ProcessOutcome.ACK

    assert client.fetch_calls == [1]
    assert len(client.status_calls) == 2
    assert client.status_calls[0] == (1001, {"status": "JUDGING"})
    _, terminal = client.status_calls[1]
    assert terminal == {
        "status": "AC",
        "time_ms": 30,
        "memory_kb": 12000,
        "passed_cases": 2,
        "total_cases": 2,
        "error_output": "",
        "failed_case": None,
    }
    # 题目配置的 1000ms / 128MB 优先于 MQ 消息里的 2000ms / 256MB
    assert len(sandbox.calls) == 1
    call = sandbox.calls[0]
    assert call["language"] == "python"
    assert call["code"] == "print(1)\n"
    assert call["test_cases"] == TESTCASES_DATA["test_cases"]
    assert call["time_limit_ms"] == 1000
    assert call["memory_limit_mb"] == 128


def test_wa_payload_contains_failed_case():
    failed = {
        "case_index": 2,
        "input": "2 2\n",
        "expected": "4\n",
        "actual": "99\n",
    }
    sandbox_result = JudgeResult(STATUS_WA, 1, 3, 45, 9000, "", failed)
    processor, client, sandbox = make_processor()
    sandbox.result = sandbox_result

    outcome = processor.process(make_task())
    assert outcome == ProcessOutcome.ACK
    terminal = client.status_calls[-1][1]
    assert terminal["status"] == "WA"
    assert terminal["passed_cases"] == 1
    assert terminal["total_cases"] == 3
    assert terminal["failed_case"] == failed
    assert terminal["time_ms"] == 45
    assert terminal["memory_kb"] == 9000


def test_tle_payload_keeps_failed_case_and_error_output():
    failed = {"case_index": 1, "input": "", "expected": "", "actual": ""}
    sandbox_result = JudgeResult(
        STATUS_TLE, 0, 1, 1205, 14320, "Time limit exceeded: 超过时间限制 1000 ms", failed
    )
    processor, client, sandbox = make_processor()
    sandbox.result = sandbox_result

    outcome = processor.process(make_task())
    assert outcome == ProcessOutcome.ACK
    terminal = client.status_calls[-1][1]
    assert terminal["status"] == "TLE"
    assert terminal["failed_case"] == failed
    assert "超过时间限制" in terminal["error_output"]


def test_ce_payload_has_null_failed_case():
    sandbox_result = JudgeResult(STATUS_CE, 0, 2, 0, 0, "SyntaxError: invalid syntax", None)
    processor, client, sandbox = make_processor()
    sandbox.result = sandbox_result

    outcome = processor.process(make_task())
    assert outcome == ProcessOutcome.ACK
    terminal = client.status_calls[-1][1]
    assert terminal["status"] == STATUS_CE
    assert terminal["failed_case"] is None
    assert "SyntaxError" in terminal["error_output"]


def test_to_status_payload_never_sends_failed_case_for_ac_ce_se():
    for status in (STATUS_AC, STATUS_CE, STATUS_SE):
        result = JudgeResult(status, 0, 1, 0, 0, "", {"case_index": 1})
        assert result.to_status_payload()["failed_case"] is None


def test_fetch_retry_then_success():
    processor, client, sandbox = make_processor(
        fetch_errors=[RuntimeError("temporary-1"), RuntimeError("temporary-2")]
    )
    outcome = processor.process(make_task())
    assert outcome == ProcessOutcome.ACK
    assert client.fetch_calls == [1, 1, 1]
    assert [payload.get("status") for _, payload in client.status_calls] == ["JUDGING", "AC"]
    assert len(sandbox.calls) == 1


def test_fetch_failure_after_retries_writes_se():
    processor, client, sandbox = make_processor(
        fetch_errors=[RuntimeError("down-1"), RuntimeError("down-2"), RuntimeError("down-3")]
    )
    outcome = processor.process(make_task())
    assert outcome == ProcessOutcome.ACK
    assert client.fetch_calls == [1, 1, 1]
    assert sandbox.calls == []
    assert len(client.status_calls) == 2
    _, terminal = client.status_calls[-1]
    assert terminal["status"] == STATUS_SE
    assert terminal["failed_case"] is None
    assert terminal["total_cases"] == 0
    assert terminal["passed_cases"] == 0
    assert terminal["error_output"].strip() != ""
    assert len(terminal["error_output"].encode("utf-8")) <= 1024


def test_judging_writeback_failure_returns_retry_without_judging():
    processor, client, sandbox = make_processor(
        status_errors=[RuntimeError("db-1"), RuntimeError("db-2"), RuntimeError("db-3")]
    )
    outcome = processor.process(make_task())
    assert outcome == ProcessOutcome.RETRY
    assert [payload for _, payload in client.status_calls] == [
        {"status": "JUDGING"},
        {"status": "JUDGING"},
        {"status": "JUDGING"},
    ]
    assert client.fetch_calls == []
    assert sandbox.calls == []


def test_terminal_writeback_transient_failure_retries_then_acks():
    # 第 1 次（JUDGING）成功，第 2 次（终态首次）失败，第 3 次重试成功
    processor, client, sandbox = make_processor(status_errors=[None, RuntimeError("blip")])
    outcome = processor.process(make_task())
    assert outcome == ProcessOutcome.ACK
    assert len(client.status_calls) == 3
    assert client.status_calls[-1][1]["status"] == STATUS_AC


def test_terminal_writeback_failure_after_retries_returns_retry():
    processor, client, sandbox = make_processor(
        status_errors=[None, RuntimeError("db-1"), RuntimeError("db-2"), RuntimeError("db-3")]
    )
    outcome = processor.process(make_task())
    assert outcome == ProcessOutcome.RETRY
    statuses = [payload.get("status") for _, payload in client.status_calls]
    assert statuses == ["JUDGING", "AC", "AC", "AC"]


def test_limits_fall_back_to_message_then_settings_defaults():
    data_without_limits = {"test_cases": [{"input": "", "output": ""}]}
    processor, client, sandbox = make_processor(testcases=data_without_limits)
    outcome = processor.process(make_task(time_limit_ms=1500, memory_limit_mb=300))
    assert outcome == ProcessOutcome.ACK
    assert sandbox.calls[0]["time_limit_ms"] == 1500
    assert sandbox.calls[0]["memory_limit_mb"] == 300

    task_without_limits = make_task()
    del task_without_limits["time_limit_ms"]
    del task_without_limits["memory_limit_mb"]
    processor2, _, sandbox2 = make_processor(testcases=data_without_limits)
    outcome2 = processor2.process(task_without_limits)
    assert outcome2 == ProcessOutcome.ACK
    assert sandbox2.calls[0]["time_limit_ms"] == 2000
    assert sandbox2.calls[0]["memory_limit_mb"] == 256


def test_invalid_messages_are_acked_without_side_effects():
    processor, client, sandbox = make_processor(make_settings(judge_max_code_bytes=32))
    bad_messages = [
        None,
        "not-a-dict",
        [],
        {},
        {"problem_id": 1, "language": "python", "code": "print(1)\n"},  # 缺 submission_id
        {"submission_id": "abc", "problem_id": 1, "language": "python", "code": "print(1)\n"},
        make_task(submission_id=0),
        make_task(problem_id=-1),
        make_task(language="java"),
        make_task(code=""),
        make_task(code="   \n"),
        make_task(code="print(1)\n" + "#" * 100),  # 超过 max bytes
    ]
    for message in bad_messages:
        assert processor.process(message) == ProcessOutcome.ACK
    assert client.status_calls == []
    assert client.fetch_calls == []
    assert sandbox.calls == []


def test_sandbox_exception_is_written_as_se():
    processor, client, sandbox = make_processor()
    sandbox.error = RuntimeError("boom")
    outcome = processor.process(make_task())
    assert outcome == ProcessOutcome.ACK
    terminal = client.status_calls[-1][1]
    assert terminal["status"] == STATUS_SE
    assert terminal["failed_case"] is None
    assert "boom" in terminal["error_output"]
    assert terminal["total_cases"] == 2
