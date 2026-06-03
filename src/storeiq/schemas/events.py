"""Canonical event schema.

The raw CV feed gives us THREE differently-shaped event families (see
data/samples/sample_events.jsonl):

  1. entry / exit        -> store_code, event_timestamp, id_token,  gender_pred, age_pred
  2. zone_entered/exited -> store_id,   event_time,      track_id,  gender,      age
  3. queue_completed/...  -> store_id,   queue_*_ts,      track_id,  gender,      age

Same concepts, three field-naming conventions, two identity spaces, and string
booleans ("Yes"/"No"). Downstream code should NEVER see that mess. Everything is
normalized into ONE `CanonicalEvent` envelope here, and the normalizer records
every fix-up it made in `ingest_warnings` so data-quality is observable, not
silently swallowed.

Design choice — one flat-ish envelope over per-type classes: analytics joins,
the event bus, and the API all want a single stable shape they can filter by
`event_type` / `event_category`. Sub-objects (`zone`, `queue`, `person`) stay
optional so each event only carries what it has.
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class EventType(str, Enum):
    ENTRY = "entry"
    EXIT = "exit"
    ZONE_ENTERED = "zone_entered"
    ZONE_EXITED = "zone_exited"
    QUEUE_COMPLETED = "queue_completed"
    QUEUE_ABANDONED = "queue_abandoned"


class EventCategory(str, Enum):
    FOOTFALL = "footfall"   # entry / exit
    ZONE = "zone"           # zone_entered / zone_exited
    QUEUE = "queue"         # queue_completed / queue_abandoned


_TYPE_TO_CATEGORY = {
    EventType.ENTRY: EventCategory.FOOTFALL,
    EventType.EXIT: EventCategory.FOOTFALL,
    EventType.ZONE_ENTERED: EventCategory.ZONE,
    EventType.ZONE_EXITED: EventCategory.ZONE,
    EventType.QUEUE_COMPLETED: EventCategory.QUEUE,
    EventType.QUEUE_ABANDONED: EventCategory.QUEUE,
}


def category_for(event_type: EventType) -> EventCategory:
    return _TYPE_TO_CATEGORY[event_type]


class Gender(str, Enum):
    F = "F"
    M = "M"
    U = "U"  # unknown / unclassified — never drop the person, just mark unknown


class ZoneType(str, Enum):
    SHELF = "SHELF"
    DISPLAY = "DISPLAY"
    BILLING = "BILLING"
    OTHER = "OTHER"


class PersonAttributes(BaseModel):
    """Who/what the event is about.

    Two identity spaces coexist and CANNOT be naively joined:
      - `id_token`  : a cross-camera re-identification token (entry/exit feed)
      - `track_id`  : a per-camera tracker id (zone/queue feed)
    We keep both verbatim and expose `key` for any best-effort joining, but the
    README is explicit that linking the two requires a re-ID step we don't fake.
    """

    model_config = ConfigDict(use_enum_values=True)

    id_token: Optional[str] = None        # e.g. "ID_60001"
    track_id: Optional[int] = None        # e.g. 101
    is_staff: Optional[bool] = None
    gender: Gender = Gender.U
    age: Optional[int] = None
    age_bucket: Optional[str] = None
    is_face_hidden: Optional[bool] = None
    group_id: Optional[str] = None
    group_size: Optional[int] = None

    @property
    def key(self) -> str:
        """Best-effort stable identity for de-dup / dwell pairing."""
        if self.id_token:
            return f"tok:{self.id_token}"
        if self.track_id is not None:
            return f"trk:{self.track_id}"
        return "anon"


class ZoneInfo(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    zone_id: str
    zone_name: Optional[str] = None
    zone_type: ZoneType = ZoneType.OTHER
    is_revenue_zone: bool = False
    hotspot_x: Optional[float] = None
    hotspot_y: Optional[float] = None


class QueueInfo(BaseModel):
    queue_event_id: Optional[str] = None
    join_ts: Optional[datetime] = None
    served_ts: Optional[datetime] = None
    exit_ts: Optional[datetime] = None
    wait_seconds: Optional[float] = None
    position_at_join: Optional[int] = None
    abandoned: bool = False


class CanonicalEvent(BaseModel):
    """The one shape the entire system speaks downstream of ingestion."""

    model_config = ConfigDict(use_enum_values=True)

    event_id: str
    event_type: EventType
    event_category: EventCategory
    timestamp: datetime              # canonical UTC-naive event time
    store_id: str                    # normalized, e.g. "ST1076"
    camera_id: str                   # normalized, e.g. "CAM6"
    camera_raw: Optional[str] = None # original camera string, kept for audit

    person: PersonAttributes = Field(default_factory=PersonAttributes)
    zone: Optional[ZoneInfo] = None
    queue: Optional[QueueInfo] = None

    # Provenance + data-quality. Never silently swallow a fix-up.
    source: str = "replay"           # replay | cv | synthetic
    ingest_warnings: list[str] = Field(default_factory=list)
    raw: dict[str, Any] = Field(default_factory=dict, repr=False)
