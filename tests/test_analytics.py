"""Analytics correctness against the provided 13-event sample (known answers)."""
import pytest

from storeiq.analytics.engine import AnalyticsEngine
from storeiq.analytics.store import AnalyticsStore
from storeiq.ingest.replayer import load_all


@pytest.fixture
def engine():
    store = AnalyticsStore(":memory:")
    for e in load_all():           # the provided sample
        store.insert_event(e)
    return AnalyticsEngine(store)


def test_footfall_counts(engine):
    ov = engine.overview()
    assert ov["footfall"]["entries"] == 3
    assert ov["footfall"]["exits"] == 1
    assert ov["footfall"]["current_occupancy"] == 2


def test_dwell_matches_sample(engine):
    # ID_60001: entry 18:10:05.120 -> exit 18:12:44.360 == 159s
    d = engine.dwell_summary()
    assert d["completed_visits"] == 1
    assert d["still_inside"] == 2
    assert d["avg_dwell_seconds"] == pytest.approx(159, abs=1)


def test_queue_abandonment(engine):
    q = engine.queue_analytics()
    assert q["total"] == 3
    assert q["abandoned"] == 1
    assert q["abandonment_rate"] == pytest.approx(0.333, abs=0.01)
    assert q["max_wait_seconds"] == 65


def test_zone_engagement_revenue_flag(engine):
    zones = engine.zone_engagement()
    assert len(zones) == 3
    assert all(z["is_revenue_zone"] for z in zones)   # all sample zones are revenue


def test_conversion_handles_pos_store_mismatch(engine):
    # sample events are ST1076; with no POS loaded, join must not silently lie
    conv = engine.conversion()
    assert conv["pos_join_available"] is False
    assert conv["note"]
