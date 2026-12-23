"""判题沙箱包：执行器与输出比对。"""

from .comparator import build_failed_case, outputs_match, truncate_bytes, truncate_chars
from .runner import DryRunResult, JudgeResult, Sandbox

__all__ = [
    "Sandbox",
    "JudgeResult",
    "DryRunResult",
    "outputs_match",
    "build_failed_case",
    "truncate_bytes",
    "truncate_chars",
]
