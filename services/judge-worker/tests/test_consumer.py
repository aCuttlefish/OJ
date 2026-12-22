"""RabbitMQ Consumer 测试：冻结声明参数、prefetch/manual-ack、Ack/Nack 策略（无需真实 broker）。"""

from __future__ import annotations

import json
import threading
from types import SimpleNamespace

from conftest import make_settings, wait_until

from app.worker.consumer import RabbitMQConsumer
from app.worker.processor import ProcessOutcome

TASK = {
    "submission_id": 1001,
    "problem_id": 1,
    "user_id": 2,
    "language": "python",
    "code": "print(1)\n",
    "time_limit_ms": 2000,
    "memory_limit_mb": 256,
}


class FakeChannel:
    def __init__(self) -> None:
        self.declarations: list[tuple[str, dict]] = []
        self.qos_args: dict | None = None
        self.consume_args: dict | None = None
        self.acks: list[int] = []
        self.nacks: list[tuple[int, bool]] = []
        self.stop_called = False
        self._release = threading.Event()

    def exchange_declare(self, **kwargs):
        self.declarations.append(("exchange_declare", kwargs))

    def queue_declare(self, **kwargs):
        self.declarations.append(("queue_declare", kwargs))

    def queue_bind(self, **kwargs):
        self.declarations.append(("queue_bind", kwargs))

    def basic_qos(self, **kwargs):
        self.qos_args = kwargs

    def basic_consume(self, **kwargs):
        self.consume_args = kwargs

    def basic_ack(self, delivery_tag, multiple=False):
        self.acks.append(delivery_tag)

    def basic_nack(self, delivery_tag, multiple=False, requeue=True):
        self.nacks.append((delivery_tag, requeue))

    def start_consuming(self):
        self._release.wait(timeout=2.0)

    def stop_consuming(self):
        self.stop_called = True
        self._release.set()


class FakeConnection:
    def __init__(self, channel: FakeChannel) -> None:
        self._channel = channel
        self.is_open = True
        self.closed = False
        self.threadsafe_callbacks: list = []

    def channel(self):
        return self._channel

    def add_callback_threadsafe(self, callback):
        self.threadsafe_callbacks.append(callback)
        callback()  # 模拟 pika 在连接线程上执行

    def close(self):
        self.is_open = False
        self.closed = True


class FakeProcessor:
    def __init__(self, outcome=ProcessOutcome.ACK, error=None) -> None:
        self.outcome = outcome
        self.error = error
        self.tasks: list[dict] = []

    def process(self, task):
        self.tasks.append(task)
        if self.error is not None:
            raise self.error
        return self.outcome


def make_method(delivery_tag=7, redelivered=False):
    return SimpleNamespace(delivery_tag=delivery_tag, redelivered=redelivered)


# --------------------------------------------------------------------------- #
# 声明参数与生命周期
# --------------------------------------------------------------------------- #
def test_declare_frozen_params_and_prefetch_manual_ack():
    settings = make_settings()
    processor = FakeProcessor()
    channel = FakeChannel()
    connection = FakeConnection(channel)
    consumer = RabbitMQConsumer(settings, processor, connection_factory=lambda: connection)

    consumer.start()
    try:
        assert wait_until(lambda: consumer.is_connected)
        assert channel.consume_args is not None
        assert channel.qos_args == {"prefetch_count": 1}
        assert channel.consume_args["queue"] == "oj.judge.queue"
        assert channel.consume_args["auto_ack"] is False
        assert channel.consume_args["on_message_callback"].__self__ is consumer

        declarations = dict(channel.declarations)
        assert declarations["exchange_declare"] == {
            "exchange": "oj.judge.exchange",
            "exchange_type": "direct",
            "durable": True,
            "auto_delete": False,
            "arguments": None,
        }
        assert declarations["queue_declare"] == {
            "queue": "oj.judge.queue",
            "durable": True,
            "exclusive": False,
            "auto_delete": False,
            "arguments": None,
        }
        assert declarations["queue_bind"] == {
            "queue": "oj.judge.queue",
            "exchange": "oj.judge.exchange",
            "routing_key": "judge.task",
            "arguments": None,
        }
    finally:
        consumer.stop()

    assert channel.stop_called is True
    assert connection.closed is True
    assert consumer.is_connected is False


# --------------------------------------------------------------------------- #
# Ack / Nack 策略
# --------------------------------------------------------------------------- #
def test_on_message_acks_after_successful_processing():
    processor = FakeProcessor(ProcessOutcome.ACK)
    channel = FakeChannel()
    consumer = RabbitMQConsumer(make_settings(), processor)
    consumer._on_message(channel, make_method(7), None, json.dumps(TASK).encode())
    assert channel.acks == [7]
    assert channel.nacks == []
    assert processor.tasks == [TASK]


def test_on_message_nacks_with_requeue_on_first_transient_failure():
    processor = FakeProcessor(ProcessOutcome.RETRY)
    channel = FakeChannel()
    consumer = RabbitMQConsumer(make_settings(), processor)
    consumer._on_message(channel, make_method(7, redelivered=False), None, json.dumps(TASK).encode())
    assert channel.acks == []
    assert channel.nacks == [(7, True)]


def test_on_message_drops_after_redelivery_failure():
    processor = FakeProcessor(ProcessOutcome.RETRY)
    channel = FakeChannel()
    consumer = RabbitMQConsumer(make_settings(), processor)
    consumer._on_message(channel, make_method(7, redelivered=True), None, json.dumps(TASK).encode())
    assert channel.acks == []
    assert channel.nacks == [(7, False)]


def test_on_message_acks_invalid_json_and_non_object():
    processor = FakeProcessor()
    channel = FakeChannel()
    consumer = RabbitMQConsumer(make_settings(), processor)

    consumer._on_message(channel, make_method(1), None, b"not-json")
    consumer._on_message(channel, make_method(2), None, b"[1, 2, 3]")

    assert channel.acks == [1, 2]
    assert channel.nacks == []
    assert processor.tasks == []


def test_on_message_nacks_when_processor_raises():
    processor = FakeProcessor(error=RuntimeError("unexpected"))
    channel = FakeChannel()
    consumer = RabbitMQConsumer(make_settings(), processor)
    consumer._on_message(channel, make_method(9, redelivered=False), None, json.dumps(TASK).encode())
    assert channel.acks == []
    assert channel.nacks == [(9, True)]
