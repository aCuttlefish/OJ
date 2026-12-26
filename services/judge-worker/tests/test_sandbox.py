"""判题沙箱真实执行测试：python / cpp 的 AC、WA、TLE、RE、CE 与安全隔离。

注意：本文件必须运行在 Linux 环境（依赖 prlimit、os.wait4、os.killpg、g++）。
"""

from __future__ import annotations

import os
import threading
import time

from conftest import make_settings

from app.config import (
    STATUS_AC,
    STATUS_CE,
    STATUS_MLE,
    STATUS_RE,
    STATUS_TLE,
    STATUS_WA,
)
from app.sandbox.runner import DryRunResult, JudgeResult, Sandbox

PY_ADD = "a, b = map(int, input().split())\nprint(a + b)\n"
CASES_ADD = [
    {"input": "1 2\n", "output": "3\n"},
    {"input": "1000000000 1000000000\n", "output": "2000000000\n"},
]
CPP_ADD = (
    "#include <iostream>\n"
    "int main(){long long a,b;std::cin>>a>>b;std::cout<<a+b<<\"\\n\";return 0;}\n"
)
CPP_INFINITE_LOOP = "int main(){while(true){}}\n"


def make_sandbox(**overrides) -> Sandbox:
    return Sandbox(make_settings(**overrides))


def _leftover_workdirs() -> set[str]:
    return {name for name in os.listdir("/tmp") if name.startswith("oj_judge_")}


# --------------------------------------------------------------------------- #
# Python 判题
# --------------------------------------------------------------------------- #
def test_python_ac():
    result = make_sandbox().evaluate("python", PY_ADD, CASES_ADD)
    assert result.status == STATUS_AC
    assert result.passed_cases == 2
    assert result.total_cases == 2
    assert result.failed_case is None
    assert result.error_output == ""
    assert result.time_ms >= 0
    assert result.memory_kb > 0


def test_python_wa_stops_at_first_failed_case():
    code = "a, b = map(int, input().split())\nprint(a + b if a != 2 else 99)\n"
    cases = [
        {"input": "1 2\n", "output": "3\n"},
        {"input": "2 2\n", "output": "4\n"},
        {"input": "5 5\n", "output": "10\n"},
    ]
    result = make_sandbox().evaluate("python", code, cases)
    assert result.status == STATUS_WA
    assert result.passed_cases == 1
    assert result.total_cases == 3
    assert result.failed_case is not None
    assert result.failed_case["case_index"] == 2
    assert result.failed_case["input"] == "2 2\n"
    assert result.failed_case["expected"] == "4\n"
    assert result.failed_case["actual"].strip() == "99"


def test_python_tle_infinite_loop_1000ms_is_tle_not_re():
    """任务书硬性要求：time_limit_ms=1000 的死循环必须精准判为 TLE 而非 RE。"""
    result = make_sandbox().evaluate(
        "python", "while True:\n    pass\n", [{"input": "", "output": ""}], time_limit_ms=1000
    )
    assert result.status == STATUS_TLE
    assert result.time_ms >= 1000
    assert result.passed_cases == 0
    assert result.failed_case is not None
    assert result.failed_case["case_index"] == 1
    assert result.failed_case["actual"] == ""
    assert "时间限制" in result.error_output or "time" in result.error_output.lower()


def test_python_re_zero_division():
    result = make_sandbox().evaluate(
        "python", "print(1/0)\n", [{"input": "", "output": "1\n"}]
    )
    assert result.status == STATUS_RE
    assert result.passed_cases == 0
    assert result.failed_case is not None
    assert result.failed_case["case_index"] == 1
    assert result.failed_case["actual"] == ""
    assert "ZeroDivisionError" in result.error_output
    assert len(result.error_output.encode("utf-8")) <= 1024


def test_python_memory_limit_exceeded_is_mle():
    code = "a = [1] * (10**9)\nprint(len(a))\n"
    result = make_sandbox().evaluate("python", code, [{"input": "", "output": "0\n"}])
    assert result.status == STATUS_MLE
    assert result.failed_case is not None
    assert "内存限制" in result.error_output or "Memory" in result.error_output


def test_python_rss_exceeding_64mb_limit_is_mle():
    code = "b = bytearray(80 * 1024 * 1024)\nb[0] = 1\nprint(len(b))\n"
    result = make_sandbox().evaluate(
        "python", code, [{"input": "", "output": f"{80 * 1024 * 1024}\n"}], memory_limit_mb=64
    )
    assert result.status == STATUS_MLE
    assert result.failed_case is not None
    assert result.memory_kb > 64 * 1024


def test_cpp_128mb_memory_limit_exceeded_is_mle():
    code = (
        "#include <vector>\n"
        "#include <iostream>\n"
        "int main(){std::vector<char> v(160 * 1024 * 1024, 1);std::cout<<int(v[0])<<\"\\n\";return 0;}\n"
    )
    result = make_sandbox().evaluate(
        "cpp", code, [{"input": "", "output": "1\n"}], memory_limit_mb=128
    )
    assert result.status == STATUS_MLE
    assert result.failed_case is not None


def test_cpp_stl_compiles_under_compile_prlimit():
    code = (
        "#include <algorithm>\n"
        "#include <iostream>\n"
        "#include <vector>\n"
        "int main(){std::vector<int> a={3,1,2};std::sort(a.begin(),a.end());std::cout<<a[0]<<\" \"<<a[2]<<\"\\n\";return 0;}\n"
    )
    result = make_sandbox().evaluate("cpp", code, [{"input": "", "output": "1 3\n"}])
    assert result.status == STATUS_AC


def test_python_syntax_error_is_ce():
    code = "n = int(input()\nprint(n)\n"
    result = make_sandbox().evaluate("python", code, CASES_ADD)
    assert result.status == STATUS_CE
    assert result.passed_cases == 0
    assert result.total_cases == 2
    assert result.failed_case is None
    assert "SyntaxError" in result.error_output
    assert result.time_ms == 0


# --------------------------------------------------------------------------- #
# C++ 判题
# --------------------------------------------------------------------------- #
def test_cpp_ac():
    result = make_sandbox().evaluate("cpp", CPP_ADD, CASES_ADD)
    assert result.status == STATUS_AC
    assert result.passed_cases == 2
    assert result.failed_case is None
    assert result.memory_kb > 0


def test_cpp_wa():
    code = (
        "#include <iostream>\n"
        "int main(){long long a,b;std::cin>>a>>b;std::cout<<a-b<<\"\\n\";return 0;}\n"
    )
    result = make_sandbox().evaluate("cpp", code, [{"input": "5 2\n", "output": "9\n"}])
    assert result.status == STATUS_WA
    assert result.failed_case is not None
    assert result.failed_case["case_index"] == 1
    assert result.failed_case["actual"].strip() == "3"


def test_cpp_ce():
    result = make_sandbox().evaluate("cpp", "int main( {\n", CASES_ADD)
    assert result.status == STATUS_CE
    assert result.failed_case is None
    assert result.total_cases == 2
    assert result.error_output.strip() != ""


def test_cpp_tle_infinite_loop_is_tle():
    result = make_sandbox().evaluate(
        "cpp", CPP_INFINITE_LOOP, [{"input": "", "output": ""}], time_limit_ms=1000
    )
    assert result.status == STATUS_TLE
    assert result.time_ms >= 1000
    assert result.failed_case is not None
    assert result.failed_case["case_index"] == 1


def test_cpp_re_segfault():
    code = "int main(){int *p=nullptr;*p=1;return 0;}\n"
    result = make_sandbox().evaluate("cpp", code, [{"input": "", "output": ""}])
    assert result.status == STATUS_RE
    assert result.failed_case is not None
    assert result.error_output.strip() != ""


def test_cpp_compile_error_truncated_to_1kb():
    code = "int main() {\n" + "".join(f"undeclared_name_{i};\n" for i in range(120)) + "}\n"
    result = make_sandbox().evaluate("cpp", code, CASES_ADD)
    assert result.status == STATUS_CE
    assert 0 < len(result.error_output.encode("utf-8")) <= 1024


# --------------------------------------------------------------------------- #
# 安全隔离、输出截断与清理
# --------------------------------------------------------------------------- #
def test_clean_env_whitelist_does_not_leak_container_secrets(monkeypatch):
    monkeypatch.setenv("JUDGE_WORKER_SECRET", "top-secret-value")
    monkeypatch.setenv("INTERNAL_API_TOKEN", "should-not-leak")
    code = (
        "import os\n"
        "print(os.getenv('JUDGE_WORKER_SECRET', 'NONE'), os.getenv('INTERNAL_API_TOKEN', 'NONE'))\n"
    )
    result = make_sandbox().evaluate("python", code, [{"input": "", "output": "NONE NONE\n"}])
    assert result.status == STATUS_AC, result.error_output


def test_failed_case_fields_truncated_to_500_chars():
    cases = [{"input": "1" * 2000, "output": "2" * 2000}]
    result = make_sandbox().evaluate("python", "print('x' * 2000)\n", cases)
    assert result.status == STATUS_WA
    assert len(result.failed_case["input"]) == 500
    assert len(result.failed_case["expected"]) == 500
    assert len(result.failed_case["actual"]) == 500


def test_dry_run_stdout_capture_capped_at_64kb():
    result = make_sandbox().run_single("python", "print('a' * 100000)\n")
    assert result.status == STATUS_AC
    assert len(result.stdout) == 65536


def test_outputs_match_uses_full_stdout_beyond_64kb():
    sandbox = make_sandbox()
    code = "print('a' * 70000 + 'Z')\n"
    expected_ok = "a" * 70000 + "Z\n"
    expected_diff_tail = "a" * 70000 + "Y\n"
    assert sandbox.evaluate("python", code, [{"input": "", "output": expected_ok}]).status == STATUS_AC
    assert sandbox.evaluate("python", code, [{"input": "", "output": expected_diff_tail}]).status == STATUS_WA


def test_dry_run_expected_output_variants():
    sandbox = make_sandbox()
    code = "print('hello')\n"
    assert sandbox.run_single("python", code).status == STATUS_AC
    assert sandbox.run_single("python", code, expected_output=None).status == STATUS_AC
    assert sandbox.run_single("python", code, expected_output="").status == STATUS_AC
    assert sandbox.run_single("python", code, expected_output="hello\n").status == STATUS_AC
    assert sandbox.run_single("python", code, expected_output="hello   \n\n").status == STATUS_AC
    assert sandbox.run_single("python", code, expected_output="world\n").status == STATUS_WA


def test_dry_run_re_and_tle_return_error_in_stderr():
    sandbox = make_sandbox()
    re_result = sandbox.run_single("python", "1/0\n")
    assert re_result.status == STATUS_RE
    assert "ZeroDivisionError" in re_result.stderr
    assert re_result.time_ms >= 0

    tle_result = sandbox.run_single(
        "python", "while True:\n    pass\n", time_limit_ms=1000
    )
    assert tle_result.status == STATUS_TLE
    assert tle_result.stderr != ""
    assert tle_result.time_ms >= 1000


class _SlowSandbox(Sandbox):
    """不真正起子进程的 Sandbox 替身：只统计并发执行的沙箱调用数量。"""

    def __init__(self, settings):
        super().__init__(settings)
        self.active = 0
        self.max_active = 0
        self.lock = threading.Lock()

    def _enter(self):
        with self.lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)

    def _leave(self):
        with self.lock:
            self.active -= 1

    def _evaluate_impl(self, *args, **kwargs):
        self._enter()
        try:
            time.sleep(0.08)
            return JudgeResult(STATUS_AC, 1, 1, 1, 1, "", None)
        finally:
            self._leave()

    def _run_single_impl(self, *args, **kwargs):
        self._enter()
        try:
            time.sleep(0.08)
            return DryRunResult(STATUS_AC)
        finally:
            self._leave()


def test_concurrency_semaphore_serializes_mq_judge_and_dry_run():
    sandbox = _SlowSandbox(make_settings(judge_concurrency=1))
    results = []

    def run_evaluate():
        results.append(sandbox.evaluate("python", "print(1)\n", [{"input": "", "output": "1\n"}]))

    def run_dry_run():
        results.append(sandbox.run_single("python", "print(2)\n"))

    threads = [threading.Thread(target=run_evaluate), threading.Thread(target=run_dry_run)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)
    assert len(results) == 2
    assert sandbox.max_active == 1, "JUDGE_CONCURRENCY=1 时 MQ 判题与 dry-run 不得同时进入沙箱"


def test_concurrency_semaphore_allows_configured_parallelism():
    sandbox = _SlowSandbox(make_settings(judge_concurrency=2))
    barrier = threading.Barrier(2)

    def work():
        barrier.wait(timeout=3)
        sandbox.run_single("python", "print(1)\n")

    threads = [threading.Thread(target=work) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)
    assert sandbox.max_active == 2


def test_workdir_cleaned_up_after_each_run():
    before = _leftover_workdirs()
    sandbox = make_sandbox()
    sandbox.evaluate("python", PY_ADD, CASES_ADD)
    sandbox.evaluate("cpp", "int main( {", CASES_ADD)  # CE 也要清理
    sandbox.run_single("python", "print(1)\n")
    sandbox.evaluate("python", "while True:\n    pass\n", [{"input": "", "output": ""}], time_limit_ms=1000)
    time.sleep(0.05)
    assert _leftover_workdirs() == before
