"""Alert channels — *where* an alert goes.

Every channel has the same job: take one Alert and deliver it somewhere.
That's why they all share the AlertChannel base class with a single send().

ConsoleChannel below is FINISHED — read it first, it's your template.
Then implement WebhookChannel, SlackChannel, EmailChannel.
"""
from __future__ import annotations

from abc import ABC, abstractmethod

from ..anomaly.detectors import Alert


class AlertChannel(ABC):
    """A place an alert can be delivered to."""

    name: str = "channel"

    @abstractmethod
    def send(self, alert: Alert) -> bool:
        """Deliver one alert. Return True on success, False on failure.

        Never raise — a broken channel must not crash the dispatcher. Catch your
        own errors and return False.
        """
        ...


class ConsoleChannel(AlertChannel):
    """WORKED EXAMPLE (finished). Prints the alert to the terminal.

    Copy this shape for the channels you build: do the work inside try/except,
    return True if it worked, False if it didn't.
    """

    name = "console"

    _ICON = {"critical": "🔴", "warning": "🟠", "info": "🔵"}

    def send(self, alert: Alert) -> bool:
        try:
            icon = self._ICON.get(alert.severity.value, "•")
            # flush=True so alerts appear immediately even when stdout is piped
            # (e.g. the background watcher thread under uvicorn).
            print(f"{icon} [{alert.severity.value.upper()}] "
                  f"{alert.type} @ {alert.store_id or 'ALL'} — {alert.message}", flush=True)
            return True
        except Exception:
            return False


class WebhookChannel(AlertChannel):
    """POST the alert as JSON to any URL (generic integration).

    EASIEST one — do this first to warm up.
    """

    name = "webhook"

    def __init__(self, url: str, timeout: float = 3.0) -> None:
        self.url = url
        self.timeout = timeout

    def send(self, alert: Alert) -> bool:
        try:
            import requests
            r = requests.post(self.url, json=alert.model_dump(), timeout=self.timeout)
            return bool(r.ok)
        except Exception:
            return False


class SlackChannel(AlertChannel):
    """Post a formatted message to a Slack incoming-webhook URL.

    Slack expects JSON shaped like {"text": "..."}.  (You did Slack Block Kit in
    Akatsuki — a plain "text" message is the simplest valid payload.)
    """

    name = "slack"

    def __init__(self, webhook_url: str, timeout: float = 3.0) -> None:
        self.webhook_url = webhook_url
        self.timeout = timeout

    _EMOJI = {"critical": ":rotating_light:", "warning": ":warning:", "info": ":information_source:"}

    def send(self, alert: Alert) -> bool:
        try:
            import requests
            emoji = self._EMOJI.get(alert.severity.value, ":bell:")
            text = (f"{emoji} *{alert.severity.value.upper()}* "
                    f"`{alert.type}` @ *{alert.store_id or 'ALL'}* — {alert.message}")
            r = requests.post(self.webhook_url, json={"text": text}, timeout=self.timeout)
            return bool(r.ok)
        except Exception:
            return False


class EmailChannel(AlertChannel):
    """Email the alert over SMTP.

    You've done this before in mailer.py — reuse that knowledge. Keep the SMTP
    settings as constructor args so nothing is hard-coded.
    """

    name = "email"

    def __init__(self, host: str, port: int, user: str, password: str,
                 to_addr: str, use_tls: bool = True) -> None:
        self.host, self.port = host, port
        self.user, self.password = user, password
        self.to_addr = to_addr
        self.use_tls = use_tls

    def send(self, alert: Alert) -> bool:
        try:
            import smtplib
            from email.message import EmailMessage

            msg = EmailMessage()
            msg["Subject"] = f"[StoreIQ {alert.severity.value.upper()}] {alert.type}"
            msg["From"] = self.user
            msg["To"] = self.to_addr
            body = (f"{alert.message}\n\n"
                    f"store: {alert.store_id or 'ALL'}\n"
                    f"zone:  {alert.zone_id or '-'}\n"
                    f"at:    {alert.at or '-'}\n"
                    f"evidence: {alert.evidence}\n")
            msg.set_content(body)

            with smtplib.SMTP(self.host, self.port, timeout=10) as smtp:
                if self.use_tls:
                    smtp.starttls()
                if self.user:
                    smtp.login(self.user, self.password)
                smtp.send_message(msg)
            return True
        except Exception:
            return False
