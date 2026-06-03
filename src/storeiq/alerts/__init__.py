"""Real-time alerting: push important anomalies to humans.

Pipeline:  alerts -> filter by severity -> dedup -> route to channels.

You implement the core logic (see TODO markers in channels.py + dispatcher.py).
ConsoleChannel is a finished worked-example to copy the pattern from.
"""
from .channels import (
    AlertChannel,
    ConsoleChannel,
    EmailChannel,
    SlackChannel,
    WebhookChannel,
)
from .dispatcher import AlertDispatcher

__all__ = [
    "AlertChannel",
    "ConsoleChannel",
    "EmailChannel",
    "SlackChannel",
    "WebhookChannel",
    "AlertDispatcher",
]
