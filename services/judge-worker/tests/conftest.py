"""pytest 公共夹具与测试替身（沙箱用例在 Linux 下运行，需 g++ 与 prlimit）。"""

from __future__ import annotations

import time
from contextlib import contextmanager

from app.config import Settings

TEST_TOKEN = "test-internal-token"
TEST_PROBLEM_URL = "http://problem-submission:8081"


def make_settings(**overrides) -> Settings:
    """构造测试用 Settings（static 模式，不连 Nacos / RabbitMQ）。"""
    defaults = dict(
        discovery_mode="static",
        internal_api_token=TEST_TOKEN,
        problem_service_url=TEST_PROBLEM_URL,
        judge_default_time_ms=2000,
        judge_default_memory_mb=256,
        judge_concurrency=1,
        judge_max_code_bytes=65536,
    )
    defaults.update(overrides)
    return Settings(**defaults)


class FakeConsumer:
    """Consumer 替身：只记录 start/stop 调用并暴露可控的 is_connected 状态。"""

    def __init__(self, connected: bool = True) -> None:
        self.connected = connected
        self.started = 0
        self.stopped = 0

    @property
    def is_connected(self) -> bool:
        return self.connected

    def start(self) -> None:
        self.started += 1

    def stop(self) -> None:
        self.stopped += 1


@contextmanager
def app_client(app):
    """with app_client(app) as client：触发 FastAPI lifespan 并返回 TestClient。"""
    from fastapi.testclient import TestClient

    with TestClient(app) as client:
        yield client


def wait_until(predicate, timeout: float = 3.0, interval: float = 0.01) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False
