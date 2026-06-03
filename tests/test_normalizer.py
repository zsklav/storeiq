"""The normalizer is the data-quality contract — test the messy cases hard."""
from storeiq.ingest.normalizer import (
    normalize_camera_id,
    normalize_event,
    normalize_store_id,
)
from storeiq.schemas.events import EventCategory, Gender


def test_store_id_normalization():
    assert normalize_store_id("store_1076")[0] == "ST1076"
    assert normalize_store_id("ST1076")[0] == "ST1076"
    assert normalize_store_id("ST1008")[0] == "ST1008"
    # rewrite is flagged, identity is not
    assert normalize_store_id("store_1076")[1] is not None
    assert normalize_store_id("ST1076")[1] is None
    # missing -> not dropped, flagged
    canon, warn = normalize_store_id(None)
    assert canon == "ST_UNKNOWN" and warn


def test_camera_id_normalization():
    assert normalize_camera_id("cam1")[0] == "CAM1"
    assert normalize_camera_id("CAM2")[0] == "CAM2"
    assert normalize_camera_id("PURPLLE_MUM_1076_CAM6")[0] == "CAM6"
    # original kept for audit
    assert normalize_camera_id("PURPLLE_MUM_1076_CAM6")[1] == "PURPLLE_MUM_1076_CAM6"


def test_entry_event_field_mapping():
    raw = {
        "event_type": "entry", "id_token": "ID_1", "store_code": "store_1076",
        "camera_id": "cam1", "event_timestamp": "2026-03-08T18:10:05.120000",
        "is_staff": False, "gender_pred": "F", "age_pred": 28, "age_bucket": "25-34",
        "is_face_hidden": False, "group_id": None, "group_size": None,
    }
    e = normalize_event(raw)
    assert e.event_category == EventCategory.FOOTFALL
    assert e.store_id == "ST1076"
    assert e.camera_id == "CAM1"
    assert e.person.gender == Gender.F.value
    assert e.person.id_token == "ID_1"
    # store + camera rewrites both recorded
    assert len(e.ingest_warnings) == 2


def test_zone_event_string_boolean_and_drift():
    raw = {
        "event_type": "zone_entered", "track_id": 101, "store_id": "ST1076",
        "camera_id": "CAM2", "zone_id": "Z01", "zone_name": "Left Shelf",
        "zone_type": "SHELF", "is_revenue_zone": "Yes",
        "event_time": "2026-03-08T18:10:45.280000", "gender": "F", "age": 28,
    }
    e = normalize_event(raw)
    assert e.event_category == EventCategory.ZONE
    assert e.zone.is_revenue_zone is True       # "Yes" -> True
    assert e.zone.zone_type == "SHELF"
    assert e.person.track_id == 101             # uses track_id, not id_token


def test_unknown_event_type_is_dropped_not_crashed():
    assert normalize_event({"event_type": "teleport"}) is None


def test_missing_gender_becomes_unknown_not_dropped():
    e = normalize_event({"event_type": "entry", "store_code": "ST1", "camera_id": "CAM1",
                         "event_timestamp": "2026-03-08T18:10:05"})
    assert e is not None
    assert e.person.gender == Gender.U.value


def test_bad_timestamp_is_flagged_not_fatal():
    e = normalize_event({"event_type": "entry", "store_code": "ST1", "camera_id": "CAM1",
                         "event_timestamp": "not-a-date"})
    assert e is not None
    assert any("timestamp" in w for w in e.ingest_warnings)
