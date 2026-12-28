"""RabbitMQ 判题任务消费者（后台守护线程）。

队列声明参数（docs/03-api-contract.md 第 7 节）：
- Exchange ``oj.judge.exchange``（``direct``, ``durable=True``, ``auto_delete=False``, ``arguments=None``）
- Queue ``oj.judge.queue``（``durable=True``, ``auto_delete=False``, ``exclusive=False``, ``arguments=None``）
- RoutingKey ``judge.task``
- ``prefetch_count = 1`` + **Manual Ack**
- 启动失败内置重试等待（断线自动重连）。

Ack 策略：
- 处理成功 → ``basic_ack``；
- 依赖临时失败 → 首次投递 ``basic_nack(requeue=True)`` 重投一次，已重投过则 ``basic_nack(requeue=False)``
  （避免数据库长时间不可用时死循环无限重入队）。
"""

from __future__ import annotations

import json
import logging
import threading
from typing import Callable, Optional

import pika

from ..config import Settings
from .processor import ProcessOutcome, Processor

logger = logging.getLogger("judge_worker.consumer")

RECONNECT_DELAY_SECONDS = 2.0
CONNECT_TIMEOUT_SECONDS = 3.0


class RabbitMQConsumer:
    def __init__(
        self,
        settings: Settings,
        processor: Processor,
        connection_factory: Optional[Callable[[], object]] = None,
    ) -> None:
        self.settings = settings
        self.processor = processor
        self._connection_factory = connection_factory or self._default_connection
        self._stop_event = threading.Event()
        self._connected = threading.Event()
        self._state_lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._connection = None
        self._channel = None
        self.reconnect_delay_seconds = RECONNECT_DELAY_SECONDS

    # ------------------------------------------------------------------ #
    # 状态与生命周期
    # ------------------------------------------------------------------ #
    @property
    def is_connected(self) -> bool:
        return self._connected.is_set()

    def _default_connection(self):
        params = pika.URLParameters(self.settings.rabbitmq_url)
        params.socket_timeout = CONNECT_TIMEOUT_SECONDS
        params.connection_attempts = 1
        return pika.BlockingConnection(params)

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run, name="rabbitmq-judge-consumer", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        with self._state_lock:
            connection = self._connection
            channel = self._channel
        if connection is not None:
            try:
                if channel is not None and hasattr(connection, "add_callback_threadsafe"):
                    connection.add_callback_threadsafe(channel.stop_consuming)
                elif hasattr(connection, "close"):
                    connection.close()
            except Exception as exc:  # pragma: no cover - 防御性
                logger.warning("停止 RabbitMQ 消费连接时出错：%s", exc)
                try:
                    connection.close()
                except Exception:
                    pass
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=5.0)
        self._thread = None

    # ------------------------------------------------------------------ #
    # 主循环（自动重连）
    # ------------------------------------------------------------------ #
    def _run(self) -> None:
        while not self._stop_event.is_set():
            connection = None
            try:
                connection = self._connection_factory()
                if self._stop_event.is_set():
                    break
                channel = connection.channel()
                with self._state_lock:
                    self._connection = connection
                    self._channel = channel
                self._declare(channel)
                channel.basic_qos(prefetch_count=1)
                channel.basic_consume(
                    queue=self.settings.rabbitmq_queue,
                    on_message_callback=self._on_message,
                    auto_ack=False,
                )
                if self._stop_event.is_set():
                    break
                self._connected.set()
                logger.info(
                    "RabbitMQ consumer 已启动 queue=%s exchange=%s routing_key=%s prefetch=1 manual_ack=True",
                    self.settings.rabbitmq_queue,
                    self.settings.rabbitmq_exchange,
                    self.settings.rabbitmq_routing_key,
                )
                channel.start_consuming()
            except Exception as exc:
                if not self._stop_event.is_set():
                    logger.warning(
                        "RabbitMQ 消费连接异常（%.1fs 后重连）：%s",
                        self.reconnect_delay_seconds, exc,
                    )
            finally:
                self._connected.clear()
                with self._state_lock:
                    self._connection = None
                    self._channel = None
                if connection is not None:
                    try:
                        if getattr(connection, "is_open", True):
                            connection.close()
                    except Exception:  # pragma: no cover - 防御性
                        pass
            if self._stop_event.wait(self.reconnect_delay_seconds):
                break

    def _declare(self, channel) -> None:
        # 保持与发布端声明参数一致：禁止额外附加死信参数（否则触发 406 PRECONDITION_FAILED）
        channel.exchange_declare(
            exchange=self.settings.rabbitmq_exchange,
            exchange_type="direct",
            durable=True,
            auto_delete=False,
            arguments=None,
        )
        channel.queue_declare(
            queue=self.settings.rabbitmq_queue,
            durable=True,
            exclusive=False,
            auto_delete=False,
            arguments=None,
        )
        channel.queue_bind(
            queue=self.settings.rabbitmq_queue,
            exchange=self.settings.rabbitmq_exchange,
            routing_key=self.settings.rabbitmq_routing_key,
            arguments=None,
        )

    # ------------------------------------------------------------------ #
    # 消息处理
    # ------------------------------------------------------------------ #
    def _on_message(self, channel, method, properties, body) -> None:
        delivery_tag = method.delivery_tag
        redelivered = bool(getattr(method, "redelivered", False))
        try:
            raw = body.decode("utf-8") if isinstance(body, (bytes, bytearray)) else str(body)
            task = json.loads(raw)
        except Exception as exc:
            logger.error("判题消息不是合法 JSON，直接丢弃：%s", exc)
            channel.basic_ack(delivery_tag=delivery_tag)
            return
        if not isinstance(task, dict):
            logger.error("判题消息不是 JSON 对象，直接丢弃")
            channel.basic_ack(delivery_tag=delivery_tag)
            return

        try:
            outcome = self.processor.process(task)
        except Exception as exc:  # pragma: no cover - Processor 已兜底
            logger.exception("Processor 未捕获异常：%s", exc)
            outcome = ProcessOutcome.RETRY

        if outcome == ProcessOutcome.ACK:
            channel.basic_ack(delivery_tag=delivery_tag)
        elif not redelivered:
            logger.warning("判题任务临时失败，requeue 重投一次 submission_id=%s", task.get("submission_id"))
            channel.basic_nack(delivery_tag=delivery_tag, requeue=True)
        else:
            logger.error("判题任务重投后仍失败，放弃消息 submission_id=%s", task.get("submission_id"))
            channel.basic_nack(delivery_tag=delivery_tag, requeue=False)
