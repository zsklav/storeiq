"""Raw event -> CanonicalEvent normalization.

This is the contract boundary of the system: the ONLY place that knows the raw
feed is messy. Three jobs:

  1. Map 3 field-naming conventions onto one envelope.
  2. Repair / canonicalize dirty values (store IDs, camera IDs, "Yes"/"No"
     booleans, single-char gender, dual date+time columns, nulls).
  3. Record every repair in `ingest_warnings` so data quality is *observable*.

Guiding rule: NEVER drop an event because a field is missing or malformed.
Degrade gracefully (unknown gender, null age) and flag it. A dropped person is
a footfall undercount; a flagged one is still countable.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime
from typing import Any, Optional

from dateutil import parser as dtparser

from ..schemas.events import (
    CanonicalEvent,
    EventType,
    Gender,
    PersonAttributes,
    QueueInfo,
    ZoneInfo,
    ZoneType,
    category_for,
)

_DIGITS = re.compile(r"(\d+)")
_CAM = re.compile(r"cam[_-]?(\d+)", re.IGNORECASE)
_TRUE = {"yes", "true", "1", "y", "t"}
_FALSE = {"no", "false", "0", "n", "f"}


def normalize_store_id(raw: Any) -> tuple[str, Optional[str]]:
    """`store_1076` / `ST1076` / `ST1008` -> canonical `ST1076`.

    Returns (canonical, warning|None). Anything without digits is passed through
    upper-cased and flagged rather than dropped.
    """
    if raw is None:
        return "ST_UNKNOWN", "missing store id"
    s = str(raw).strip()
    m = _DIGITS.search(s)
    if not m:
        return s.upper(), f"store id '{s}' has no numeric part"
    canon = f"ST{m.group(1)}"
    warn = None if canon == s else f"store id '{s}' -> '{canon}'"
    return canon, warn


def normalize_camera_id(raw: Any) -> tuple[str, Optional[str], Optional[str]]:
    """`cam1` / `CAM2` / `PURPLLE_MUM_1076_CAM6` -> canonical `CAM6`.

    Returns (canonical, raw_string, warning|None). Keeps the original string for
    audit because the prefix encodes store/location we may want later.
    """
    if raw is None:
        return "CAM_UNKNOWN", None, "missing camera id"
    s = str(raw).strip()
    m = _CAM.search(s)
    if not m:
        return s.upper(), s, f"camera id '{s}' not in CAM<n> form"
    canon = f"CAM{m.group(1)}"
    warn = None if canon == s else f"camera id '{s}' -> '{canon}'"
    return canon, s, warn


def _coerce_bool(value: Any) -> Optional[bool]:
    """Handle real booleans AND string booleans ('Yes'/'No')."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    s = str(value).strip().lower()
    if s in _TRUE:
        return True
    if s in _FALSE:
        return False
    return None


def _coerce_gender(value: Any) -> Gender:
    if value is None:
        return Gender.U
    s = str(value).strip().upper()
    if s in ("F", "FEMALE"):
        return Gender.F
    if s in ("M", "MALE"):
        return Gender.M
    return Gender.U


def _parse_ts(value: Any, warnings: list[str], field: str) -> Optional[datetime]:
    if value is None:
        return None
    try:
        return dtparser.parse(str(value))
    except (ValueError, OverflowError):
        warnings.append(f"unparseable timestamp in '{field}': {value!r}")
        return None


def _stable_id(raw: dict[str, Any]) -> str:
    """Deterministic id when the feed gives none (reproducible across runs)."""
    blob = "|".join(f"{k}={raw.get(k)}" for k in sorted(raw))
    return "evt_" + hashlib.sha1(blob.encode()).hexdigest()[:16]


def normalize_event(raw: dict[str, Any], source: str = "replay") -> Optional[CanonicalEvent]:
    """Convert one raw feed record into a CanonicalEvent.

    Returns None only if the record has no recognizable event_type (truly
    unusable); everything else is repaired and kept.
    """
    warnings: list[str] = []

    type_str = str(raw.get("event_type", "")).strip().lower()
    try:
        event_type = EventType(type_str)
    except ValueError:
        return None  # unknown event family — cannot place it on any pipeline

    category = category_for(event_type)

    # --- store id: field name differs per family --------------------------
    store_raw = raw.get("store_id", raw.get("store_code"))
    store_id, w = normalize_store_id(store_raw)
    if w:
        warnings.append(w)

    # --- camera id --------------------------------------------------------
    camera_id, camera_raw, w = normalize_camera_id(raw.get("camera_id"))
    if w:
        warnings.append(w)

    # --- timestamp: field name differs per family -------------------------
    ts_raw = raw.get("event_timestamp") or raw.get("event_time") or raw.get("queue_join_ts")
    timestamp = _parse_ts(ts_raw, warnings, "timestamp")
    if timestamp is None:
        warnings.append("no usable timestamp; event will be hard to time-bucket")
        # keep it anyway, pinned to epoch so it is visible as broken, not lost
        timestamp = datetime(1970, 1, 1)

    # --- person attributes: gender_pred/gender, age_pred/age --------------
    person = PersonAttributes(
        id_token=raw.get("id_token"),
        track_id=raw.get("track_id"),
        is_staff=_coerce_bool(raw.get("is_staff")),
        gender=_coerce_gender(raw.get("gender_pred", raw.get("gender"))),
        age=raw.get("age_pred", raw.get("age")),
        age_bucket=raw.get("age_bucket"),
        is_face_hidden=_coerce_bool(raw.get("is_face_hidden")),
        group_id=raw.get("group_id"),
        group_size=raw.get("group_size"),
    )
    if person.id_token is None and person.track_id is None:
        warnings.append("event has neither id_token nor track_id (anonymous)")

    # --- zone (zone + queue families) -------------------------------------
    zone: Optional[ZoneInfo] = None
    if raw.get("zone_id"):
        zt_raw = str(raw.get("zone_type", "OTHER")).strip().upper()
        try:
            zone_type = ZoneType(zt_raw)
        except ValueError:
            zone_type = ZoneType.OTHER
            warnings.append(f"unknown zone_type '{zt_raw}' -> OTHER")
        rev = _coerce_bool(raw.get("is_revenue_zone"))
        zone = ZoneInfo(
            zone_id=str(raw["zone_id"]),
            zone_name=raw.get("zone_name"),
            zone_type=zone_type,
            is_revenue_zone=bool(rev),
            hotspot_x=raw.get("zone_hotspot_x"),
            hotspot_y=raw.get("zone_hotspot_y"),
        )

    # --- queue family -----------------------------------------------------
    queue: Optional[QueueInfo] = None
    if category == category.QUEUE:
        queue = QueueInfo(
            queue_event_id=raw.get("queue_event_id"),
            join_ts=_parse_ts(raw.get("queue_join_ts"), warnings, "queue_join_ts"),
            served_ts=_parse_ts(raw.get("queue_served_ts"), warnings, "queue_served_ts"),
            exit_ts=_parse_ts(raw.get("queue_exit_ts"), warnings, "queue_exit_ts"),
            wait_seconds=raw.get("wait_seconds"),
            position_at_join=raw.get("queue_position_at_join"),
            abandoned=bool(_coerce_bool(raw.get("abandoned"))),
        )

    event_id = raw.get("queue_event_id") or _stable_id(raw)

    return CanonicalEvent(
        event_id=event_id,
        event_type=event_type,
        event_category=category,
        timestamp=timestamp,
        store_id=store_id,
        camera_id=camera_id,
        camera_raw=camera_raw,
        person=person,
        zone=zone,
        queue=queue,
        source=source,
        ingest_warnings=warnings,
        raw=raw,
    )
