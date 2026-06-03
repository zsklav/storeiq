"""API smoke tests via FastAPI TestClient (autoplay off -> deterministic)."""
import os

import pytest
from fastapi.testclient import TestClient

# Disable the background stream so the API serves only the deterministic
# 13-event sample backfill during tests.
os.environ["STOREIQ_AUTOPLAY"] = "false"

from storeiq.api.main import app  # noqa: E402


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_overview_endpoint(client):
    r = client.get("/api/overview")
    body = r.json()
    assert r.status_code == 200
    assert body["footfall"]["entries"] == 3


def test_anomalies_endpoint(client):
    r = client.get("/api/anomalies")
    assert r.status_code == 200
    assert "alerts" in r.json()


def test_ingest_gateway_normalizes_and_accepts(client):
    raw = {
        "event_type": "entry", "id_token": "ID_LIVE", "store_code": "store_1076",
        "camera_id": "cam1", "event_timestamp": "2026-03-08T18:20:00",
    }
    r = client.post("/api/ingest", json=raw)
    assert r.status_code == 200
    body = r.json()
    assert body["accepted"] is True
    assert body["store_id"] == "ST1076"          # normalized on the way in
    assert any("store id" in w for w in body["warnings"])


def test_ingest_rejects_unknown_event(client):
    r = client.post("/api/ingest", json={"event_type": "teleport"})
    assert r.status_code == 422


def test_alert_channels_lists_console(client):
    r = client.get("/api/alerts/channels")
    assert r.status_code == 200
    assert "console" in r.json()["channels"]


def test_alert_check_dispatches_and_dedups(client):
    first = client.post("/api/alerts/check").json()
    second = client.post("/api/alerts/check").json()
    assert "sent" in first
    # everything sent on the first pass is deduped on the second
    assert second["sent"] == 0


def test_daily_trends_endpoint(client):
    r = client.get("/api/trends/daily")
    assert r.status_code == 200
    assert "days" in r.json()


def test_websocket_live_pushes_snapshot(client):
    with client.websocket_connect("/ws/live") as ws:
        snap = ws.receive_json()
    assert "occupancy" in snap and "events" in snap


def test_insights_summary_endpoint(client):
    r = client.get("/api/insights/summary")
    assert r.status_code == 200
    assert r.json()["summary"]


def test_insights_ask_endpoint(client):
    r = client.post("/api/insights/ask", json={"question": "what was the busiest hour?"})
    assert r.status_code == 200
    assert "answer" in r.json()


def test_insights_ask_requires_question(client):
    r = client.post("/api/insights/ask", json={})
    assert r.status_code == 422


def test_api_key_auth_enforced_when_set(client, monkeypatch):
    monkeypatch.setenv("STOREIQ_API_KEY", "secret123")
    # protected route without key -> 401
    assert client.get("/api/overview").status_code == 401
    # with correct key -> 200
    assert client.get("/api/overview", headers={"X-API-Key": "secret123"}).status_code == 200
    # health stays public
    assert client.get("/health").status_code == 200
