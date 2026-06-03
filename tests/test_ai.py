"""AI insights — test the deterministic (no-key) path so CI is hermetic."""
import pytest

from storeiq.ai.insights import InsightEngine
from storeiq.analytics.engine import AnalyticsEngine
from storeiq.analytics.store import AnalyticsStore
from storeiq.anomaly.detectors import AnomalyDetector
from storeiq.ingest.normalizer import normalize_event
from storeiq.ingest.synthetic import generate_store_day


@pytest.fixture
def insights(monkeypatch):
    # force the offline path regardless of the dev machine's env
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("STOREIQ_ANTHROPIC_KEY", raising=False)
    store = AnalyticsStore(":memory:")
    for r in generate_store_day(n_visitors=120, seed=7):
        e = normalize_event(r, "synthetic")
        if e:
            store.insert_event(e)
    engine = AnalyticsEngine(store)
    return InsightEngine(engine, AnomalyDetector(store))


def test_facts_are_grounded(insights):
    f = insights.facts()
    assert f["visitors"] > 0
    assert f["busiest_hour"] is not None
    assert "conversion" in f and "top_zones" in f


def test_daily_summary_template(insights):
    out = insights.daily_summary()
    assert out["source"] == "template"
    assert str(out["facts"]["visitors"]) in out["summary"]   # grounded in real number


def test_ask_busiest_hour(insights):
    out = insights.ask("what was the busiest hour?")
    assert out["source"] == "template"
    assert out["facts"]["busiest_hour"] in out["answer"]


def test_ask_routes_by_topic(insights):
    assert "abandonment" in insights.ask("how is billing doing?")["answer"].lower()
    assert "zone" in insights.ask("which zone is most popular?")["answer"].lower()
    assert "visitor" in insights.ask("how many people came?")["answer"].lower()
