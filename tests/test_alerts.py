"""Feature 1 contract — make these pass by implementing:
   - AlertDispatcher.dispatch  (the filter -> dedup -> route brain)
   - WebhookChannel.send

Run just this file while you work:   pytest tests/test_alerts.py -q
"""
import pytest

from storeiq.alerts.channels import AlertChannel, WebhookChannel
from storeiq.alerts.dispatcher import AlertDispatcher
from storeiq.anomaly.detectors import Alert, Severity


def make_alert(alert_id: str, severity: Severity) -> Alert:
    return Alert(alert_id=alert_id, type="test", severity=severity,
                 store_id="ST1099", message="test alert")


class FakeChannel(AlertChannel):
    """Captures what it was asked to send; can simulate failure."""
    name = "fake"

    def __init__(self, ok: bool = True):
        self.ok = ok
        self.received: list[Alert] = []

    def send(self, alert: Alert) -> bool:
        self.received.append(alert)
        return self.ok


# ---- dispatcher: FILTER ---------------------------------------------------
def test_dispatch_filters_below_min_severity():
    ch = FakeChannel()
    d = AlertDispatcher(channels=[ch], min_severity=Severity.WARNING)
    summary = d.dispatch([
        make_alert("a1", Severity.INFO),       # below threshold -> skip
        make_alert("a2", Severity.WARNING),    # ok
        make_alert("a3", Severity.CRITICAL),   # ok
    ])
    assert summary["sent"] == 2
    assert summary["skipped_low_severity"] == 1
    assert {a.alert_id for a in ch.received} == {"a2", "a3"}


# ---- dispatcher: DEDUP ----------------------------------------------------
def test_dispatch_dedups_repeated_alerts():
    ch = FakeChannel()
    d = AlertDispatcher(channels=[ch], min_severity=Severity.WARNING)
    first = d.dispatch([make_alert("dup", Severity.CRITICAL)])
    second = d.dispatch([make_alert("dup", Severity.CRITICAL)])  # same id again
    assert first["sent"] == 1
    assert second["sent"] == 0
    assert second["skipped_duplicate"] == 1
    assert len(ch.received) == 1   # delivered only once across both scans


# ---- dispatcher: ROUTE ----------------------------------------------------
def test_dispatch_routes_to_all_channels_and_counts_deliveries():
    good, bad = FakeChannel(ok=True), FakeChannel(ok=False)
    d = AlertDispatcher(channels=[good, bad], min_severity=Severity.INFO)
    summary = d.dispatch([make_alert("x", Severity.CRITICAL)])
    # both channels were tried...
    assert len(good.received) == 1 and len(bad.received) == 1
    # ...the alert counts as sent (we tried + recorded it)...
    assert summary["sent"] == 1
    # ...but only the successful delivery is counted.
    assert summary["deliveries"] == 1


# ---- WebhookChannel.send --------------------------------------------------
def test_webhook_channel_posts_json(monkeypatch):
    captured = {}

    class FakeResp:
        ok = True

    def fake_post(url, json=None, timeout=None):
        captured["url"] = url
        captured["json"] = json
        return FakeResp()

    import requests
    monkeypatch.setattr(requests, "post", fake_post)

    ch = WebhookChannel(url="http://example.test/hook")
    ok = ch.send(make_alert("w1", Severity.CRITICAL))
    assert ok is True
    assert captured["url"] == "http://example.test/hook"
    assert captured["json"]["alert_id"] == "w1"


def test_webhook_channel_returns_false_on_error(monkeypatch):
    def boom(*a, **k):
        raise ConnectionError("network down")

    import requests
    monkeypatch.setattr(requests, "post", boom)
    ch = WebhookChannel(url="http://example.test/hook")
    assert ch.send(make_alert("w2", Severity.CRITICAL)) is False
