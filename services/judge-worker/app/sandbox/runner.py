"""受限判题沙箱执行器。

安全设计（docs/tasks/task-4-liugangfu-judge-deploy.md 2.1）：
- 每次判题在 ``/tmp`` 下创建唯一临时目录，``finally`` 彻底清理；
- 编译（g++ / py_compile）与运行（python / cpp）全部使用**最小环境变量白名单**
  ``{"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": workdir, "TMPDIR": workdir}``，
  绝不继承容器环境变量；
- 严禁``preexec_fn``：统一用 Linux 原生 ``prlimit`` 包裹执行，设置 ``--cpu`` / ``--as`` / ``--fsize``；
- stdout/stderr 重定向到工作目录内的临时文件，只读取前 64KB（防止死循环狂打输出撑爆容器）；
- 用 ``os.wait4`` 读取单次精确 ``ru_maxrss``（不被历史 g++ 编译峰值污染）；
- wall-clock 超时用 ``os.killpg`` 强杀整个进程组（``start_new_session=True``）。
"""

from __future__ import annotations

import logging
import math
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from typing import Any, Iterable, Optional

from ..config import (
    STATUS_AC,
    STATUS_CE,
    STATUS_MLE,
    STATUS_RE,
    STATUS_SE,
    STATUS_TLE,
    STATUS_WA,
    SUPPORTED_LANGUAGES,
    Settings,
)
from ..observability import JUDGE_TASKS_TOTAL
from .comparator import build_failed_case, outputs_match, truncate_bytes

logger = logging.getLogger("judge_worker.sandbox")

READ_LIMIT_BYTES = 65536          # 捕获 stdout/stderr 的最大展示读取量（64KB）
COMPARE_LIMIT_BYTES = 1048576     # 用于答案比对的 stdout 读取上限（1MB，对齐 --fsize）
ERROR_LIMIT_BYTES = 1024          # 回写/返回报错信息的截断上限（1KB）
FSIZE_LIMIT_BYTES = 1048576       # 单文件输出上限（1MB，防爆盘）
COMPILE_AS_LIMIT_BYTES = 448 * 1024 * 1024   # 编译期虚拟内存上限（448MB < 容器 512m）
COMPILE_FSIZE_LIMIT_BYTES = 16 * 1024 * 1024 # 编译期产物上限（16MB）
PYTHON_VA_FLOOR_MB = 192          # Python 解释器虚拟内存兜底
PYTHON_VA_EXTRA_MB = 64           # Python 运行时额外 VA 余量
CPP_VA_FLOOR_MB = 64              # C++ 动态库虚拟内存兜底
CPP_VA_EXTRA_MB = 32              # C++ 运行时额外 VA 余量
SANDBOX_MAX_AS_MB = 448           # 单容器 512MB 下的虚拟内存保护顶
SANDBOX_PATH = "/usr/local/bin:/usr/bin:/bin"
WALL_CLOCK_GRACE_SECONDS = 0.2    # wall-clock 超时 = time_limit + 0.2s
POLL_INTERVAL_SECONDS = 0.002     # os.wait4(WNOHANG) 轮询间隔
WORKDIR_PREFIX = "oj_judge_"


@dataclass
class JudgeResult:
    """一次完整判题（多测试用例）的终态结果。"""

    status: str
    passed_cases: int = 0
    total_cases: int = 0
    time_ms: int = 0
    memory_kb: int = 0
    error_output: str = ""
    failed_case: Optional[dict] = None

    def to_status_payload(self) -> dict:
        """转换为 problem-submission ``PUT /internal/v1/submissions/:id/status`` 请求体。"""
        failed = (
            self.failed_case
            if self.status in {STATUS_WA, STATUS_TLE, STATUS_MLE, STATUS_RE}
            else None
        )
        return {
            "status": self.status,
            "time_ms": int(self.time_ms),
            "memory_kb": int(self.memory_kb),
            "passed_cases": int(self.passed_cases),
            "total_cases": int(self.total_cases),
            "error_output": truncate_bytes(self.error_output or "", ERROR_LIMIT_BYTES),
            "failed_case": failed,
        }


@dataclass
class DryRunResult:
    """``POST /internal/v1/judge/dry-run`` 的响应 data。"""

    status: str
    stdout: str = ""
    stderr: str = ""
    time_ms: int = 0
    memory_kb: int = 0

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "time_ms": int(self.time_ms),
            "memory_kb": int(self.memory_kb),
        }


@dataclass
class _CompileResult:
    ok: bool
    error: str = ""


@dataclass
class _RunOutcome:
    kind: str  # OK | TLE | MLE | RE | SE
    exit_code: int = 0
    term_signal: int = 0
    stdout: str = ""
    full_stdout: str = ""
    stderr: str = ""
    time_ms: int = 0
    memory_kb: int = 0


def _looks_like_mle(
    exit_code: int,
    term_signal: int,
    stderr: str,
    memory_kb: int,
    memory_limit_kb: int,
) -> bool:
    if memory_limit_kb > 0 and memory_kb > memory_limit_kb:
        return True
    if exit_code != 0:
        err_lower = (stderr or "").lower()
        if (
            "MemoryError" in (stderr or "")
            or "std::bad_alloc" in (stderr or "")
            or "cannot allocate memory" in err_lower
            or term_signal == signal.SIGKILL
        ):
            return True
    return False


def _read_limited(path: str, limit: int) -> str:
    try:
        with open(path, "rb") as handle:
            data = handle.read(limit)
    except OSError:
        return ""
    return data.decode("utf-8", errors="replace")


class Sandbox:
    """无状态沙箱执行器（Settings 不可变，可被多线程共享）。"""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        # MQ 判题线程与 dry-run 线程池共享同一信号量：单容器内同时只允许 JUDGE_CONCURRENCY 个编译/运行
        self._semaphore = threading.Semaphore(max(1, settings.judge_concurrency))

    # ------------------------------------------------------------------ #
    # 对外入口
    # ------------------------------------------------------------------ #
    def evaluate(
        self,
        language: str,
        code: str,
        test_cases: Iterable[dict],
        time_limit_ms: Optional[int] = None,
        memory_limit_mb: Optional[int] = None,
    ) -> JudgeResult:
        """对一组隐藏测试用例完整判题，返回终态 JudgeResult。"""
        self._semaphore.acquire()
        try:
            result = self._evaluate_impl(language, code, test_cases, time_limit_ms, memory_limit_mb)
        finally:
            self._semaphore.release()
        JUDGE_TASKS_TOTAL.labels(status=result.status).inc()
        return result

    def run_single(
        self,
        language: str,
        code: str,
        stdin: str = "",
        expected_output: Optional[str] = None,
        time_limit_ms: Optional[int] = None,
        memory_limit_mb: Optional[int] = None,
    ) -> DryRunResult:
        """dry-run 单次试运行：``expected_output`` 缺省 / None / "" 时跳过输出比对。"""
        self._semaphore.acquire()
        try:
            result = self._run_single_impl(
                language, code, stdin, expected_output, time_limit_ms, memory_limit_mb
            )
        finally:
            self._semaphore.release()
        JUDGE_TASKS_TOTAL.labels(status=result.status).inc()
        return result

    # ------------------------------------------------------------------ #
    # 内部实现
    # ------------------------------------------------------------------ #
    def _limits(self, time_limit_ms: Optional[int], memory_limit_mb: Optional[int]) -> tuple[int, int]:
        time_ms = int(time_limit_ms) if time_limit_ms else self.settings.judge_default_time_ms
        memory_mb = int(memory_limit_mb) if memory_limit_mb else self.settings.judge_default_memory_mb
        return time_ms, memory_mb

    def _make_workdir(self) -> str:
        base = "/tmp" if os.path.isdir("/tmp") else None
        return tempfile.mkdtemp(prefix=WORKDIR_PREFIX, dir=base)

    @staticmethod
    def _clean_env(workdir: str) -> dict[str, str]:
        # 安全硬要求：绝不继承容器/宿主机环境变量
        return {"PATH": SANDBOX_PATH, "HOME": workdir, "TMPDIR": workdir}

    @staticmethod
    def _write_text(path: str, text: str) -> None:
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)

    def _compile(self, language: str, workdir: str, code: str) -> _CompileResult:
        """编译期：C++ 用 g++、Python 做语法检查，并统一用 prlimit 防编译炸弹。"""
        env = self._clean_env(workdir)
        if language == "python":
            self._write_text(os.path.join(workdir, "main.py"), code)
            argv = ["python3", "-I", "-m", "py_compile", "main.py"]
        elif language == "cpp":
            self._write_text(os.path.join(workdir, "main.cpp"), code)
            argv = ["g++", "-O2", "-std=c++17", "main.cpp", "-o", "main"]
        else:
            return _CompileResult(False, f"不支持的语言：{language}")

        compile_cpu = max(1, math.ceil(self.settings.compile_timeout_seconds)) + 1
        wrapped_argv = [
            "prlimit",
            f"--cpu={compile_cpu}",
            f"--as={COMPILE_AS_LIMIT_BYTES}",
            f"--fsize={COMPILE_FSIZE_LIMIT_BYTES}",
            "--",
            *argv,
        ]
        rc, out, err = self._run_compile_process(wrapped_argv, workdir, env)
        if rc is None:
            message = f"编译超时（超过 {self.settings.compile_timeout_seconds:g} 秒）"
            return _CompileResult(False, truncate_bytes(message, ERROR_LIMIT_BYTES))
        if rc != 0:
            message = err.strip() or out.strip() or f"编译失败（退出码 {rc}）"
            return _CompileResult(False, truncate_bytes(message, ERROR_LIMIT_BYTES))
        return _CompileResult(True)

    def _run_compile_process(
        self, argv: list[str], workdir: str, env: dict[str, str]
    ) -> tuple[Optional[int], str, str]:
        out_path = os.path.join(workdir, "compile.out")
        err_path = os.path.join(workdir, "compile.err")
        with open(out_path, "wb") as out_f, open(err_path, "wb") as err_f:
            try:
                proc = subprocess.Popen(
                    argv,
                    cwd=workdir,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=out_f,
                    stderr=err_f,
                    start_new_session=True,
                )
            except OSError as exc:
                return -1, "", f"无法启动编译进程：{exc}"
            try:
                rc: Optional[int] = proc.wait(timeout=self.settings.compile_timeout_seconds)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
                try:
                    proc.wait(timeout=5.0)
                except subprocess.TimeoutExpired:  # pragma: no cover - 防御性
                    proc.kill()
                    proc.wait()
                rc = None
        return rc, _read_limited(out_path, READ_LIMIT_BYTES), _read_limited(err_path, READ_LIMIT_BYTES)

    def _run_case(
        self,
        language: str,
        workdir: str,
        stdin_text: str,
        time_limit_ms: int,
        memory_limit_mb: int,
    ) -> _RunOutcome:
        """执行单个测试用例：prlimit 包裹 → 文件重定向 → os.wait4 精确测量 → 超时杀进程组。"""
        env = self._clean_env(workdir)
        # RLIMIT_CPU 必须 ceil(ms/1000)+1，防止 1000ms 题设成 1 秒导致内核提前发 SIGXCPU 误判 RE
        cpu_seconds = math.ceil(time_limit_ms / 1000.0) + 1
        if language == "python":
            as_mb = max(memory_limit_mb + PYTHON_VA_EXTRA_MB, PYTHON_VA_FLOOR_MB)
        else:
            as_mb = max(memory_limit_mb + CPP_VA_EXTRA_MB, CPP_VA_FLOOR_MB)
        if memory_limit_mb <= SANDBOX_MAX_AS_MB:
            as_mb = min(as_mb, SANDBOX_MAX_AS_MB)
        as_bytes = as_mb * 1024 * 1024
        memory_limit_kb = memory_limit_mb * 1024

        if language == "python":
            inner = ["python3", "-I", "main.py"]
        elif language == "cpp":
            inner = ["./main"]
        else:
            return _RunOutcome(kind="SE", stderr=f"不支持的语言：{language}")

        argv = [
            "prlimit",
            f"--cpu={cpu_seconds}",
            f"--as={as_bytes}",
            f"--fsize={FSIZE_LIMIT_BYTES}",
            "--",
            *inner,
        ]

        input_path = os.path.join(workdir, "input.txt")
        out_path = os.path.join(workdir, "stdout.txt")
        err_path = os.path.join(workdir, "stderr.txt")
        self._write_text(input_path, stdin_text or "")

        wall_limit = time_limit_ms / 1000.0 + WALL_CLOCK_GRACE_SECONDS

        with open(input_path, "rb") as in_f, open(out_path, "wb") as out_f, open(err_path, "wb") as err_f:
            started = time.monotonic()
            try:
                proc = subprocess.Popen(
                    argv,
                    cwd=workdir,
                    env=env,
                    stdin=in_f,
                    stdout=out_f,
                    stderr=err_f,
                    start_new_session=True,
                )
            except OSError as exc:
                return _RunOutcome(kind="SE", stderr=f"无法启动沙箱进程：{exc}")

            timed_out = False
            status = 0
            rusage = None
            try:
                while True:
                    reaped_pid, wait_status, wait_rusage = os.wait4(proc.pid, os.WNOHANG)
                    if reaped_pid == proc.pid:
                        status = wait_status
                        rusage = wait_rusage
                        break
                    if (time.monotonic() - started) >= wall_limit:
                        timed_out = True
                        try:
                            os.killpg(proc.pid, signal.SIGKILL)
                        except (ProcessLookupError, PermissionError):
                            pass
                        _, status, rusage = os.wait4(proc.pid, 0)
                        break
                    time.sleep(POLL_INTERVAL_SECONDS)
            except ChildProcessError:  # pragma: no cover - 极端情况（子进程已被回收）
                return _RunOutcome(kind="SE", stderr="子进程状态丢失")

            elapsed_ms = max(0, int(round((time.monotonic() - started) * 1000)))

        # 子进程已被 os.wait4 回收：同步 Popen.returncode，避免其析构/后续 poll 再次 waitpid
        exit_code = os.waitstatus_to_exitcode(status)
        try:
            proc.returncode = exit_code
        except Exception:  # pragma: no cover - 防御性
            pass

        term_signal = os.WTERMSIG(status) if os.WIFSIGNALED(status) else 0
        full_stdout = _read_limited(out_path, COMPARE_LIMIT_BYTES)
        stdout = truncate_bytes(full_stdout, READ_LIMIT_BYTES)
        stderr = _read_limited(err_path, READ_LIMIT_BYTES)
        memory_kb = int(getattr(rusage, "ru_maxrss", 0) or 0)

        if timed_out:
            return _RunOutcome("TLE", exit_code, term_signal, stdout, full_stdout, stderr, elapsed_ms, memory_kb)
        if term_signal in (signal.SIGXCPU, signal.SIGKILL) and elapsed_ms >= time_limit_ms:
            # 契约：因 SIGXCPU 或 SIGKILL 退出且耗时 >= time_limit_ms，同样判 TLE
            return _RunOutcome("TLE", exit_code, term_signal, stdout, full_stdout, stderr, elapsed_ms, memory_kb)
        if term_signal == signal.SIGXCPU:
            # 多线程等场景下 CPU 时间先于 wall-clock 触顶，同样属于超时
            return _RunOutcome("TLE", exit_code, term_signal, stdout, full_stdout, stderr, elapsed_ms, memory_kb)
        if _looks_like_mle(exit_code, term_signal, stderr, memory_kb, memory_limit_kb):
            return _RunOutcome("MLE", exit_code, term_signal, stdout, full_stdout, stderr, elapsed_ms, memory_kb)
        if exit_code != 0:
            return _RunOutcome("RE", exit_code, term_signal, stdout, full_stdout, stderr, elapsed_ms, memory_kb)
        return _RunOutcome("OK", exit_code, 0, stdout, full_stdout, stderr, elapsed_ms, memory_kb)

    @staticmethod
    def _describe_re(outcome: _RunOutcome) -> str:
        if outcome.term_signal:
            return f"进程被信号 {outcome.term_signal} 终止"
        if outcome.exit_code:
            return f"进程以非零退出码 {outcome.exit_code} 退出"
        return "运行错误"

    def _evaluate_impl(
        self,
        language: str,
        code: str,
        test_cases: Iterable[dict],
        time_limit_ms: Optional[int],
        memory_limit_mb: Optional[int],
    ) -> JudgeResult:
        cases = list(test_cases or [])
        total = len(cases)
        passed = 0
        max_time = 0
        max_mem = 0

        if language not in SUPPORTED_LANGUAGES:
            return JudgeResult(STATUS_SE, 0, total, 0, 0, f"不支持的语言：{language}", None)
        if total == 0:
            return JudgeResult(STATUS_SE, 0, 0, 0, 0, "题目没有可用的测试用例", None)

        time_ms_limit, memory_mb_limit = self._limits(time_limit_ms, memory_limit_mb)
        workdir = self._make_workdir()
        try:
            compiled = self._compile(language, workdir, code)
            if not compiled.ok:
                return JudgeResult(
                    STATUS_CE, 0, total, 0, 0, compiled.error, None
                )

            for index, case in enumerate(cases, start=1):
                if isinstance(case, dict):
                    input_text = str(case.get("input", ""))
                    expected = str(case.get("output", ""))
                else:
                    input_text, expected = "", ""
                outcome = self._run_case(
                    language, workdir, input_text, time_ms_limit, memory_mb_limit
                )
                max_time = max(max_time, outcome.time_ms)
                max_mem = max(max_mem, outcome.memory_kb)

                if outcome.kind == "SE":
                    return JudgeResult(
                        STATUS_SE, passed, total, max_time, max_mem,
                        truncate_bytes(outcome.stderr or "沙箱运行异常", ERROR_LIMIT_BYTES), None,
                    )
                if outcome.kind == "TLE":
                    message = f"Time limit exceeded: 超过时间限制 {time_ms_limit} ms"
                    return JudgeResult(
                        STATUS_TLE, passed, total, max_time, max_mem,
                        truncate_bytes(message, ERROR_LIMIT_BYTES),
                        build_failed_case(index, input_text, expected, outcome.stdout),
                    )
                if outcome.kind == "MLE":
                    message = f"Memory limit exceeded: 超过内存限制 {memory_mb_limit} MB"
                    return JudgeResult(
                        STATUS_MLE, passed, total, max_time, max_mem,
                        truncate_bytes(message, ERROR_LIMIT_BYTES),
                        build_failed_case(index, input_text, expected, outcome.stdout),
                    )
                if outcome.kind == "RE":
                    message = outcome.stderr.strip() or self._describe_re(outcome)
                    return JudgeResult(
                        STATUS_RE, passed, total, max_time, max_mem,
                        truncate_bytes(message, ERROR_LIMIT_BYTES),
                        build_failed_case(index, input_text, expected, outcome.stdout),
                    )
                if not outputs_match(outcome.full_stdout, expected):
                    return JudgeResult(
                        STATUS_WA, passed, total, max_time, max_mem, "",
                        build_failed_case(index, input_text, expected, outcome.stdout),
                    )
                passed += 1

            return JudgeResult(STATUS_AC, passed, total, max_time, max_mem, "", None)
        except Exception as exc:  # pragma: no cover - 兜底：任何沙箱内部异常都回写 SE
            logger.exception("sandbox evaluate failed: %s", exc)
            return JudgeResult(
                STATUS_SE, passed, total, max_time, max_mem,
                truncate_bytes(f"沙箱内部错误：{exc}", ERROR_LIMIT_BYTES), None,
            )
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    def _run_single_impl(
        self,
        language: str,
        code: str,
        stdin: Optional[str],
        expected_output: Optional[str],
        time_limit_ms: Optional[int],
        memory_limit_mb: Optional[int],
    ) -> DryRunResult:
        if language not in SUPPORTED_LANGUAGES:
            return DryRunResult(STATUS_SE, stderr=f"不支持的语言：{language}")
        time_ms_limit, memory_mb_limit = self._limits(time_limit_ms, memory_limit_mb)
        workdir = self._make_workdir()
        try:
            compiled = self._compile(language, workdir, code)
            if not compiled.ok:
                return DryRunResult(STATUS_CE, stderr=compiled.error)

            outcome = self._run_case(
                language, workdir, stdin or "", time_ms_limit, memory_mb_limit
            )
            stderr = truncate_bytes(outcome.stderr, ERROR_LIMIT_BYTES)
            if outcome.kind == "SE":
                return DryRunResult(
                    STATUS_SE, outcome.stdout, stderr or "沙箱运行异常",
                    outcome.time_ms, outcome.memory_kb,
                )
            if outcome.kind == "TLE":
                message = f"Time limit exceeded: 超过时间限制 {time_ms_limit} ms"
                return DryRunResult(
                    STATUS_TLE, outcome.stdout, message, outcome.time_ms, outcome.memory_kb
                )
            if outcome.kind == "MLE":
                message = f"Memory limit exceeded: 超过内存限制 {memory_mb_limit} MB"
                return DryRunResult(
                    STATUS_MLE, outcome.stdout, message, outcome.time_ms, outcome.memory_kb
                )
            if outcome.kind == "RE":
                message = stderr.strip() or self._describe_re(outcome)
                return DryRunResult(
                    STATUS_RE, outcome.stdout, message, outcome.time_ms, outcome.memory_kb
                )

            skip_compare = expected_output is None or expected_output == ""
            if skip_compare or outputs_match(outcome.full_stdout, expected_output):
                status = STATUS_AC
            else:
                status = STATUS_WA
            return DryRunResult(
                status, outcome.stdout, stderr, outcome.time_ms, outcome.memory_kb
            )
        except Exception as exc:  # pragma: no cover - 兜底
            logger.exception("sandbox dry-run failed: %s", exc)
            return DryRunResult(
                STATUS_SE, stderr=truncate_bytes(f"沙箱内部错误：{exc}", ERROR_LIMIT_BYTES)
            )
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
