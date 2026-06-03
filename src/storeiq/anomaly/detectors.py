"""Anomaly detection.

Two complementary strategies, because store anomalies aren't one thing:

  RULE-BASED (operational, explainable): after-hours activity, zone crowding,
  loitering, billing meltdown. These map to actions a manager takes today, and
  the alert says exactly why it fired — essential for trust.

  STATISTICAL (unsupervised): footfall per time-bucket fed to IsolationForest
  (falls back to robust z-score on small samples) to catch spikes/drops no rule
  anticipates.

Each detector emits Alert objects with severity + human-readable evidence.
Thresholds live in config so they're tunable per store, not hard-coded.
"""
from __future__ import annotations

from enum import Enum
from typing import Any, Optional

import numpy as np
from pydantic import BaseModel, Field

from ..config import settings
from ..analytics.store import AnalyticsStore


class Severity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class Alert(BaseModel):
    alert_id: str
    type: str
    severity: Severity
    store_id: Optional[str] = None
    zone_id: Optional[str] = None
    at: Optional[str] = None              # ISO timestamp or window label
    message: str
    evidence: dict[str, Any] = Field(default_factory=dict)


class AnomalyDetector:
    def __init__(self, store: AnalyticsStore) -> None:
        self.store = store

    def scan(self, store_id: Optional[str] = None) -> list[Alert]:
        alerts: list[Alert] = []
        alerts += self._after_hours(store_id)
        alerts += self._crowding(store_id)
        alerts += self._loitering(store_id)
        alerts += self._billing_meltdown(store_id)
        alerts += self._footfall_statistical(store_id)
        sev_rank = {Severity.CRITICAL: 0, Severity.WARNING: 1, Severity.INFO: 2}
        alerts.sort(key=lambda a: (sev_rank[a.severity], a.at or ""))
        return alerts

    def _sf(self, store_id, params):
        if store_id:
            params.append(store_id)
            return "AND store_id = ?"
        return ""

    # -- rule: activity outside opening hours ------------------------------
    def _after_hours(self, store_id) -> list[Alert]:
        p: list = []
        sf = self._sf(store_id, p)
        rows = self.store.query(
            f"""SELECT event_id, store_id, ts, id_token, is_face_hidden,
                       hour(ts) AS hr
                FROM events
                WHERE event_type='entry'
                  AND (hour(ts) < {settings.store_open_hour}
                       OR hour(ts) >= {settings.store_close_hour}) {sf}
                ORDER BY ts""",
            p,
        )
        out = []
        for r in rows:
            masked = bool(r["is_face_hidden"])
            out.append(Alert(
                alert_id=f"afterhours:{r['event_id']}",
                type="after_hours_entry",
                severity=Severity.CRITICAL if masked else Severity.WARNING,
                store_id=r["store_id"], at=str(r["ts"]),
                message=(f"Entry at {r['ts']} — store closed "
                         f"({settings.store_open_hour:02d}:00–{settings.store_close_hour:02d}:00)"
                         + (" by a face-hidden person" if masked else "")),
                evidence={"id_token": r["id_token"], "hour": r["hr"], "face_hidden": masked},
            ))
        return out

    # -- rule: too many people in a zone within a short window -------------
    def _crowding(self, store_id) -> list[Alert]:
        p: list = []
        sf = self._sf(store_id, p)
        # bucket zone_entered into 60s windows; flag windows over occupancy cap
        rows = self.store.query(
            f"""SELECT zone_id, any_value(zone_name) AS zone_name, store_id,
                       time_bucket(INTERVAL '60 seconds', ts) AS w,
                       count(*) AS arrivals
                FROM events
                WHERE event_type='zone_entered' {sf}
                GROUP BY zone_id, store_id, w
                HAVING count(*) > {settings.crowd_zone_occupancy}
                ORDER BY arrivals DESC""",
            p,
        )
        return [
            Alert(
                alert_id=f"crowd:{r['zone_id']}:{r['w']}",
                type="zone_crowding",
                severity=Severity.WARNING if r["arrivals"] <= settings.crowd_zone_occupancy * 2 else Severity.CRITICAL,
                store_id=r["store_id"], zone_id=r["zone_id"], at=str(r["w"]),
                message=f"{r['arrivals']} people entered '{r['zone_name']}' within 60s "
                        f"(cap {settings.crowd_zone_occupancy}) — possible crowding/safety risk",
                evidence={"arrivals": r["arrivals"], "window": str(r["w"])},
            )
            for r in rows
        ]

    # -- rule: a visitor lingering far longer than normal ------------------
    def _loitering(self, store_id) -> list[Alert]:
        p: list = []
        sf = self._sf(store_id, p)
        rows = self.store.query(
            f"""WITH visits AS (
                  SELECT id_token, store_id,
                         min(ts) FILTER (WHERE event_type='entry') AS en,
                         max(ts) FILTER (WHERE event_type='exit')  AS ex
                  FROM events WHERE event_category='footfall' {sf}
                  GROUP BY id_token, store_id
                )
                SELECT id_token, store_id, en, ex,
                       date_diff('second', en, ex) AS dwell
                FROM visits
                WHERE ex IS NOT NULL AND date_diff('second', en, ex) > {settings.loiter_dwell_seconds}
                ORDER BY dwell DESC""",
            p,
        )
        return [
            Alert(
                alert_id=f"loiter:{r['id_token']}",
                type="loitering",
                severity=Severity.INFO if r["dwell"] < settings.loiter_dwell_seconds * 4 else Severity.WARNING,
                store_id=r["store_id"], at=str(r["en"]),
                message=f"Visitor {r['id_token']} stayed {int(r['dwell'] // 60)} min "
                        f"(threshold {settings.loiter_dwell_seconds // 60} min)",
                evidence={"dwell_seconds": int(r["dwell"])},
            )
            for r in rows
        ]

    # -- rule: billing queue degradation -----------------------------------
    def _billing_meltdown(self, store_id) -> list[Alert]:
        p: list = []
        sf = self._sf(store_id, p)
        rows = self.store.query(
            f"""SELECT store_id, time_bucket(INTERVAL '600 seconds', ts) AS w,
                       count(*) AS total,
                       count(*) FILTER (WHERE abandoned) AS abandoned,
                       round(avg(wait_seconds),1) AS avg_wait,
                       max(wait_seconds) AS max_wait
                FROM events WHERE event_category='queue' {sf}
                GROUP BY store_id, w
                HAVING count(*) >= 3 AND (
                    count(*) FILTER (WHERE abandoned)::DOUBLE / count(*) >= {settings.queue_abandon_rate_warn}
                    OR avg(wait_seconds) >= {settings.queue_wait_warn_seconds}
                )
                ORDER BY w""",
            p,
        )
        out = []
        for r in rows:
            rate = round(r["abandoned"] / r["total"], 2) if r["total"] else 0
            out.append(Alert(
                alert_id=f"queue:{r['store_id']}:{r['w']}",
                type="billing_meltdown",
                severity=Severity.CRITICAL if rate >= settings.queue_abandon_rate_warn else Severity.WARNING,
                store_id=r["store_id"], at=str(r["w"]),
                message=f"Billing degraded around {r['w']}: avg wait {r['avg_wait']}s, "
                        f"abandonment {int(rate*100)}% ({r['abandoned']}/{r['total']})",
                evidence={"avg_wait": r["avg_wait"], "max_wait": r["max_wait"],
                          "abandonment_rate": rate, "samples": r["total"]},
            ))
        return out

    # -- statistical: unusual footfall buckets -----------------------------
    def _footfall_statistical(self, store_id) -> list[Alert]:
        p: list = []
        sf = self._sf(store_id, p)
        rows = self.store.query(
            f"""SELECT time_bucket(INTERVAL '300 seconds', ts) AS w, count(*) AS n
                FROM events WHERE event_type='entry' {sf}
                GROUP BY w ORDER BY w""",
            p,
        )
        if len(rows) < 6:
            return []  # not enough history to call anything anomalous
        counts = np.array([r["n"] for r in rows], dtype=float)
        flags = self._isolation_or_zscore(counts)
        out = []
        for r, (is_anom, score) in zip(rows, flags):
            if not is_anom:
                continue
            out.append(Alert(
                alert_id=f"footfall:{r['w']}",
                type="footfall_anomaly",
                severity=Severity.WARNING,
                store_id=store_id, at=str(r["w"]),
                message=f"Unusual footfall at {r['w']}: {r['n']} entries/5min "
                        f"(anomaly score {score:.2f})",
                evidence={"entries": r["n"], "score": round(float(score), 3)},
            ))
        return out

    @staticmethod
    def _isolation_or_zscore(counts: np.ndarray):
        """IsolationForest when we have enough points; robust z-score otherwise."""
        n = len(counts)
        if n >= 12:
            try:
                from sklearn.ensemble import IsolationForest
                clf = IsolationForest(contamination=0.12, random_state=0)
                X = counts.reshape(-1, 1)
                pred = clf.fit_predict(X)             # -1 = anomaly
                scores = -clf.score_samples(X)        # higher = more anomalous
                return [(p == -1, s) for p, s in zip(pred, scores)]
            except Exception:
                pass
        # robust z-score via median absolute deviation
        med = np.median(counts)
        mad = np.median(np.abs(counts - med)) or 1.0
        z = 0.6745 * (counts - med) / mad
        return [(abs(zi) > 3.5, abs(zi)) for zi in z]
