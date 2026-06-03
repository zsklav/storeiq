"""Anomaly detectors fire on the right signals and stay quiet otherwise."""
from storeiq.analytics.store import AnalyticsStore
from storeiq.anomaly.detectors import AnomalyDetector, Severity
from storeiq.ingest.normalizer import normalize_event
from storeiq.ingest.synthetic import generate_store_day


def _store_with_synthetic():
    store = AnalyticsStore(":memory:")
    for r in generate_store_day(n_visitors=200, seed=7):
        e = normalize_event(r, "synthetic")
        if e:
            store.insert_event(e)
    return store


def test_synthetic_day_triggers_expected_anomalies():
    det = AnomalyDetector(_store_with_synthetic())
    alerts = det.scan()
    types = {a.type for a in alerts}
    # the generator embeds all of these
    assert "after_hours_entry" in types
    assert "zone_crowding" in types
    assert "billing_meltdown" in types


def test_after_hours_masked_entry_is_critical():
    det = AnomalyDetector(_store_with_synthetic())
    after_hours = [a for a in det.scan() if a.type == "after_hours_entry"]
    assert after_hours
    # injected after-hours entries are face-hidden -> escalated to CRITICAL
    assert any(a.severity == Severity.CRITICAL for a in after_hours)


def test_clean_stream_has_no_after_hours():
    """A store that only operated during open hours raises no after-hours alert."""
    store = AnalyticsStore(":memory:")
    raw = {
        "event_type": "entry", "id_token": "ID_1", "store_code": "store_1",
        "camera_id": "cam1", "event_timestamp": "2026-03-10T14:00:00",
    }
    e = normalize_event(raw)
    store.insert_event(e)
    det = AnomalyDetector(store)
    assert not [a for a in det.scan() if a.type == "after_hours_entry"]
