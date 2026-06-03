"""DuckDB-backed analytical store.

Why DuckDB: the workload is OLAP (group-by / window queries over an append-only
event log + POS), it's embedded (zero infra for the demo), columnar (fast on
exactly these scans), and speaks real SQL. In production this same SQL targets
ClickHouse/Postgres; DuckDB lets us prove the analytics now without standing up
a warehouse.

Concurrency: the streaming consumer writes while the API reads. DuckDB allows
one writer; we serialize all access behind a lock and hand each caller its own
cursor. That's enough for a single-box deployment and keeps the code honest
about the constraint (documented in the README).
"""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Optional

import duckdb

from ..config import settings
from ..schemas.events import CanonicalEvent
from ..schemas.pos import PosTransaction

_DDL = """
CREATE TABLE IF NOT EXISTS events (
    event_id        VARCHAR PRIMARY KEY,
    event_type      VARCHAR,
    event_category  VARCHAR,
    ts              TIMESTAMP,
    store_id        VARCHAR,
    camera_id       VARCHAR,
    id_token        VARCHAR,
    track_id        BIGINT,
    is_staff        BOOLEAN,
    gender          VARCHAR,
    age             INTEGER,
    age_bucket      VARCHAR,
    is_face_hidden  BOOLEAN,
    group_id        VARCHAR,
    group_size      INTEGER,
    zone_id         VARCHAR,
    zone_name       VARCHAR,
    zone_type       VARCHAR,
    is_revenue_zone BOOLEAN,
    hotspot_x       DOUBLE,
    hotspot_y       DOUBLE,
    queue_join_ts   TIMESTAMP,
    queue_served_ts TIMESTAMP,
    queue_exit_ts   TIMESTAMP,
    wait_seconds    DOUBLE,
    queue_position  INTEGER,
    abandoned       BOOLEAN,
    source          VARCHAR,
    n_warnings      INTEGER
);

CREATE TABLE IF NOT EXISTS pos (
    order_id      BIGINT,
    ordered_at    TIMESTAMP,
    store_id      VARCHAR,
    product_id    BIGINT,
    brand_name    VARCHAR,
    total_amount  DOUBLE,
    is_zero_value BOOLEAN
);
"""

_EVENT_COLS = [
    "event_id", "event_type", "event_category", "ts", "store_id", "camera_id",
    "id_token", "track_id", "is_staff", "gender", "age", "age_bucket",
    "is_face_hidden", "group_id", "group_size", "zone_id", "zone_name",
    "zone_type", "is_revenue_zone", "hotspot_x", "hotspot_y", "queue_join_ts",
    "queue_served_ts", "queue_exit_ts", "wait_seconds", "queue_position",
    "abandoned", "source", "n_warnings",
]


def _event_row(e: CanonicalEvent) -> tuple:
    z = e.zone
    q = e.queue
    return (
        e.event_id, _val(e.event_type), _val(e.event_category), e.timestamp,
        e.store_id, e.camera_id,
        e.person.id_token, e.person.track_id, e.person.is_staff,
        _val(e.person.gender), e.person.age, e.person.age_bucket,
        e.person.is_face_hidden, e.person.group_id, e.person.group_size,
        z.zone_id if z else None, z.zone_name if z else None,
        _val(z.zone_type) if z else None, z.is_revenue_zone if z else None,
        z.hotspot_x if z else None, z.hotspot_y if z else None,
        q.join_ts if q else None, q.served_ts if q else None,
        q.exit_ts if q else None, q.wait_seconds if q else None,
        q.position_at_join if q else None, q.abandoned if q else None,
        e.source, len(e.ingest_warnings),
    )


def _val(x: Any) -> Any:
    """enum -> value (model_config use_enum_values already does this, but events
    may arrive as enums when built in code)."""
    return getattr(x, "value", x)


class AnalyticsStore:
    def __init__(self, path: Optional[str] = None) -> None:
        self.path = path or settings.duckdb_path
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = duckdb.connect(self.path)
        self._conn.execute(_DDL)

    # -- writes ------------------------------------------------------------
    def insert_event(self, event: CanonicalEvent) -> None:
        row = _event_row(event)
        placeholders = ", ".join("?" * len(_EVENT_COLS))
        with self._lock:
            self._conn.execute(
                f"INSERT OR IGNORE INTO events ({', '.join(_EVENT_COLS)}) "
                f"VALUES ({placeholders})",
                row,
            )

    def load_pos(self, rows: list[PosTransaction]) -> int:
        if not rows:
            return 0
        data = [
            (r.order_id, r.ordered_at, r.store_id, r.product_id,
             r.brand_name, r.total_amount, r.is_zero_value)
            for r in rows
        ]
        with self._lock:
            self._conn.execute("DELETE FROM pos")
            self._conn.executemany(
                "INSERT INTO pos VALUES (?, ?, ?, ?, ?, ?, ?)", data
            )
        return len(data)

    # -- reads -------------------------------------------------------------
    def query(self, sql: str, params: Optional[list] = None) -> list[dict]:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute(sql, params or [])
            cols = [d[0] for d in cur.description] if cur.description else []
            rows = cur.fetchall()
        return [dict(zip(cols, r)) for r in rows]

    def scalar(self, sql: str, params: Optional[list] = None) -> Any:
        rows = self.query(sql, params)
        if not rows:
            return None
        return next(iter(rows[0].values()))

    def count_events(self) -> int:
        return int(self.scalar("SELECT count(*) FROM events") or 0)

    def close(self) -> None:
        with self._lock:
            self._conn.close()
