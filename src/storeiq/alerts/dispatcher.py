"""Alert dispatcher — the brain that decides what gets sent and where.

This is the heart of Feature 1. It does three things:
  1. FILTER  — only send alerts at/above a minimum severity (no INFO spam).
  2. DEDUP   — never send the same alert (same alert_id) twice.
  3. ROUTE   — hand each surviving alert to every registered channel.

You implement dispatch(). The structure + helpers are here.
"""
from __future__ import annotations

import os

from ..anomaly.detectors import Alert, Severity
from .channels import (
    AlertChannel,
    ConsoleChannel,
    EmailChannel,
    SlackChannel,
    WebhookChannel,
)

# severity ordering so we can compare "is this >= the minimum?"
_RANK = {Severity.INFO: 0, Severity.WARNING: 1, Severity.CRITICAL: 2}


class AlertDispatcher:
    def __init__(
        self,
        channels: list[AlertChannel] | None = None,
        min_severity: Severity = Severity.WARNING,
    ) -> None:
        self.channels = channels or []
        self.min_severity = min_severity
        # remembers alert_ids we've already sent, so repeats are skipped
        self._sent: set[str] = set()

    def _meets_threshold(self, alert: Alert) -> bool:
        """True if alert.severity is at least self.min_severity."""
        return _RANK[alert.severity] >= _RANK[self.min_severity]

    def dispatch(self, alerts: list[Alert]) -> dict:
        """Filter -> dedup -> route. Return a summary dict.

        Expected return shape (the test checks this):
            {
              "considered": <how many alerts came in>,
              "sent": <how many NEW alerts passed filter + dedup>,
              "skipped_low_severity": <count filtered out by severity>,
              "skipped_duplicate": <count already sent before>,
              "deliveries": <total channel.send() calls that returned True>,
            }
        """
        considered = len(alerts)
        sent = low = dup = deliveries = 0

        for alert in alerts:
            if not self._meets_threshold(alert):
                low += 1
                continue
            if alert.alert_id in self._sent:
                dup += 1
                continue
            # new + important -> route to every channel (one failure ≠ stop)
            for ch in self.channels:
                try:
                    if ch.send(alert):
                        deliveries += 1
                except Exception:
                    pass  # a broken channel must never break dispatch
            self._sent.add(alert.alert_id)
            sent += 1

        return {
            "considered": considered,
            "sent": sent,
            "skipped_low_severity": low,
            "skipped_duplicate": dup,
            "deliveries": deliveries,
        }

    def channel_names(self) -> list[str]:
        return [c.name for c in self.channels]


def build_dispatcher_from_env() -> AlertDispatcher:
    """Build a dispatcher from environment config.

    Console is always on. Slack/webhook/email turn on only if their env vars are
    set, so the demo works out of the box and real channels are opt-in.
    """
    channels: list[AlertChannel] = [ConsoleChannel()]

    if os.getenv("STOREIQ_SLACK_WEBHOOK"):
        channels.append(SlackChannel(os.environ["STOREIQ_SLACK_WEBHOOK"]))
    if os.getenv("STOREIQ_ALERT_WEBHOOK"):
        channels.append(WebhookChannel(os.environ["STOREIQ_ALERT_WEBHOOK"]))
    if os.getenv("STOREIQ_SMTP_HOST") and os.getenv("STOREIQ_ALERT_EMAIL_TO"):
        channels.append(EmailChannel(
            host=os.environ["STOREIQ_SMTP_HOST"],
            port=int(os.getenv("STOREIQ_SMTP_PORT", "587")),
            user=os.getenv("STOREIQ_SMTP_USER", ""),
            password=os.getenv("STOREIQ_SMTP_PASS", ""),
            to_addr=os.environ["STOREIQ_ALERT_EMAIL_TO"],
            use_tls=os.getenv("STOREIQ_SMTP_TLS", "true").lower() in {"1", "true", "yes"},
        ))

    try:
        min_sev = Severity(os.getenv("STOREIQ_ALERT_MIN_SEVERITY", "warning"))
    except ValueError:
        min_sev = Severity.WARNING
    return AlertDispatcher(channels=channels, min_severity=min_sev)
