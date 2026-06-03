"""Event streaming abstraction.

One interface, two backends:

  - InMemoryBus    : in-process fan-out queue. Zero dependencies, perfect for
                     the demo / tests / single-box deployment.
  - RedisStreamBus : Redis Streams with consumer groups (at-least-once, durable,
                     horizontally scalable). The production transport.

Why an abstraction and not "just Kafka"? The pipeline only needs publish + a
consumer-group read. Coding to this 2-method interface means we can run with
zero infra in the demo and swap to Redis Streams (or Kafka — same shape: append
log + consumer groups + acks) in prod without touching analytics/anomaly code.
This is the trade-off documented in the README: we proved the streaming
*pattern* end-to-end rather than spending the hackathon on broker ops.
"""
from __future__ import annotations

import queue
import threading
from abc import ABC, abstractmethod
from typing import Iterator, Optional

from ..config import settings
from ..schemas.events import CanonicalEvent


class EventBus(ABC):
    @abstractmethod
    def publish(self, event: CanonicalEvent) -> None: ...

    @abstractmethod
    def consume(self, block: bool = True) -> Iterator[CanonicalEvent]:
        """Yield events. With block=False, stops when the stream is drained."""

    def close(self) -> None:  # optional override
        pass


# --------------------------------------------------------------------------- #
# In-memory backend
# --------------------------------------------------------------------------- #
class InMemoryBus(EventBus):
    """Thread-safe in-process fan-out. Each consumer gets its own queue, so a
    producer thread and one+ consumer threads coexist (mirrors a topic with
    independent consumer groups)."""

    _SENTINEL = object()

    def __init__(self) -> None:
        self._subscribers: list[queue.Queue] = []
        self._lock = threading.Lock()
        self.published = 0

    def _new_subscriber(self) -> queue.Queue:
        q: queue.Queue = queue.Queue()
        with self._lock:
            self._subscribers.append(q)
        return q

    def publish(self, event: CanonicalEvent) -> None:
        with self._lock:
            subs = list(self._subscribers)
            self.published += 1
        for q in subs:
            q.put(event)

    def consume(self, block: bool = True) -> Iterator[CanonicalEvent]:
        q = self._new_subscriber()
        while True:
            try:
                item = q.get(timeout=None if block else 0.1)
            except queue.Empty:
                return
            if item is self._SENTINEL:
                return
            yield item

    def signal_done(self) -> None:
        """Push a sentinel so blocking consumers can exit cleanly."""
        with self._lock:
            subs = list(self._subscribers)
        for q in subs:
            q.put(self._SENTINEL)


# --------------------------------------------------------------------------- #
# Redis Streams backend
# --------------------------------------------------------------------------- #
class RedisStreamBus(EventBus):
    """Durable, multi-consumer transport via Redis Streams (XADD/XREADGROUP)."""

    def __init__(
        self,
        url: Optional[str] = None,
        stream: Optional[str] = None,
        group: Optional[str] = None,
        consumer: str = "c1",
    ) -> None:
        import redis  # lazy: only needed when this backend is selected

        self.stream = stream or settings.stream_key
        self.group = group or settings.consumer_group
        self.consumer = consumer
        self.client = redis.from_url(url or settings.redis_url, decode_responses=True)
        # idempotent group creation
        try:
            self.client.xgroup_create(self.stream, self.group, id="0", mkstream=True)
        except Exception as exc:  # BUSYGROUP if it already exists
            if "BUSYGROUP" not in str(exc):
                raise

    def publish(self, event: CanonicalEvent) -> None:
        self.client.xadd(self.stream, {"data": event.model_dump_json()})

    def consume(self, block: bool = True) -> Iterator[CanonicalEvent]:
        while True:
            resp = self.client.xreadgroup(
                self.group, self.consumer, {self.stream: ">"},
                count=100, block=2000 if block else 1,
            )
            if not resp:
                if block:
                    continue
                return
            for _stream, messages in resp:
                for msg_id, fields in messages:
                    ev = CanonicalEvent.model_validate_json(fields["data"])
                    yield ev
                    self.client.xack(self.stream, self.group, msg_id)


def get_bus() -> EventBus:
    """Factory: pick the backend from config (`STOREIQ_BUS`)."""
    if settings.bus_backend.lower() == "redis":
        return RedisStreamBus()
    return InMemoryBus()
