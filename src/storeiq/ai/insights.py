"""AI/LLM insights — a natural-language layer over the store metrics.

Two capabilities:
  1. daily_summary() — a short operator briefing of the store-day.
  2. ask(question)   — answer a free-text question ("busiest hour?", "how is
     billing doing?") grounded in the actual metrics.

Design — grounded, not hallucinated: we never let the model invent numbers. We
compute a compact `facts` dict from DuckDB and pass THAT as context; the model
only phrases what's in the facts. This is the retrieval-then-generate pattern
and keeps answers trustworthy.

Graceful degradation: with an Anthropic API key (STOREIQ_ANTHROPIC_KEY or
ANTHROPIC_API_KEY) it uses Claude; without one it falls back to deterministic,
template + keyword answers from the same facts. So the demo works offline and
upgrades to real LLM when a key is present — every response is tagged with its
`source` ("llm" | "template").
"""
from __future__ import annotations

import os
from typing import Optional

from ..analytics.engine import AnalyticsEngine
from ..anomaly.detectors import AnomalyDetector

_MODEL = os.getenv("STOREIQ_LLM_MODEL", "claude-haiku-4-5-20251001")


def _llm_key() -> Optional[str]:
    return os.getenv("STOREIQ_ANTHROPIC_KEY") or os.getenv("ANTHROPIC_API_KEY")


class InsightEngine:
    def __init__(self, engine: AnalyticsEngine, detector: AnomalyDetector) -> None:
        self.engine = engine
        self.detector = detector

    # ------------------------------------------------------------------ #
    # Facts: the grounded context (computed, never guessed)
    # ------------------------------------------------------------------ #
    def facts(self, store_id: Optional[str] = None) -> dict:
        ov = self.engine.overview(store_id)
        zones = self.engine.zone_engagement(store_id)[:5]
        alerts = self.detector.scan(store_id)
        busiest = self.engine.store.query(
            f"""SELECT hour(ts) AS hr, count(*) AS entries
                FROM events WHERE event_type='entry'
                {"AND store_id = ?" if store_id else ""}
                GROUP BY hr ORDER BY entries DESC LIMIT 1""",
            [store_id] if store_id else [],
        )
        return {
            "store_id": store_id or "ALL",
            "visitors": ov["footfall"]["unique_visitors"],
            "current_occupancy": ov["footfall"]["current_occupancy"],
            "avg_dwell_min": round((ov.get("avg_dwell_seconds") or 0) / 60, 1),
            "busiest_hour": (f"{busiest[0]['hr']:02d}:00" if busiest else None),
            "busiest_hour_entries": (busiest[0]["entries"] if busiest else 0),
            "queue_avg_wait_s": ov["queue"]["avg_wait_seconds"],
            "queue_abandonment": ov["queue"]["abandonment_rate"],
            "conversion": ov["conversion"]["funnel"],
            "top_zones": [{"zone": z["zone_name"], "dwell_s": z["avg_dwell_seconds"],
                           "visits": z["visits"], "revenue_zone": z["is_revenue_zone"]}
                          for z in zones],
            "alerts_total": len(alerts),
            "critical_alerts": [a.message for a in alerts if a.severity.value == "critical"][:5],
            "clean_rate": ov["data_quality"]["clean_rate"],
        }

    # ------------------------------------------------------------------ #
    # Daily summary
    # ------------------------------------------------------------------ #
    def daily_summary(self, store_id: Optional[str] = None) -> dict:
        f = self.facts(store_id)
        if _llm_key():
            try:
                text = self._llm(
                    system=("You are StoreIQ, a retail operations analyst. Write a crisp "
                            "4-6 sentence daily briefing for a store manager using ONLY the "
                            "facts provided. Lead with footfall, call out the billing/queue "
                            "health, the standout zone, and any critical alerts. Plain, direct."),
                    user=f"Store facts (JSON):\n{f}\n\nWrite the daily briefing.",
                )
                return {"summary": text, "source": "llm", "facts": f}
            except Exception:
                pass  # fall through to template
        return {"summary": self._template_summary(f), "source": "template", "facts": f}

    # ------------------------------------------------------------------ #
    # Free-text Q&A
    # ------------------------------------------------------------------ #
    def ask(self, question: str, store_id: Optional[str] = None) -> dict:
        f = self.facts(store_id)
        if _llm_key():
            try:
                text = self._llm(
                    system=("You are StoreIQ, a retail analytics assistant. Answer the "
                            "question using ONLY the provided store facts. If the facts don't "
                            "contain the answer, say so briefly. Be concise and specific; "
                            "quote the numbers."),
                    user=f"Store facts (JSON):\n{f}\n\nQuestion: {question}",
                )
                return {"answer": text, "source": "llm", "facts": f}
            except Exception:
                pass
        return {"answer": self._template_answer(question, f), "source": "template", "facts": f}

    # ------------------------------------------------------------------ #
    # LLM call (Anthropic) with prompt caching on the system prompt
    # ------------------------------------------------------------------ #
    def _llm(self, system: str, user: str) -> str:
        import anthropic  # lazy: only needed when a key is configured

        client = anthropic.Anthropic(api_key=_llm_key())
        resp = client.messages.create(
            model=_MODEL,
            max_tokens=400,
            system=[{"type": "text", "text": system,
                     "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": user}],
        )
        return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()

    # ------------------------------------------------------------------ #
    # Deterministic fallbacks (no key needed)
    # ------------------------------------------------------------------ #
    @staticmethod
    def _template_summary(f: dict) -> str:
        conv = f["conversion"]
        top = f["top_zones"][0]["zone"] if f["top_zones"] else "n/a"
        crit = f"{len(f['critical_alerts'])} critical alert(s)" if f["critical_alerts"] else "no critical alerts"
        return (
            f"Store {f['store_id']} had {f['visitors']} visitors today, "
            f"{f['current_occupancy']} currently inside. Peak hour was "
            f"{f['busiest_hour']} ({f['busiest_hour_entries']} entries). "
            f"Average dwell was {f['avg_dwell_min']} min and the standout zone was {top}. "
            f"Billing averaged {f['queue_avg_wait_s']}s wait with "
            f"{round((f['queue_abandonment'] or 0)*100)}% abandonment; "
            f"{conv['completed_billing']} of {conv['visitors']} visitors completed checkout. "
            f"There were {crit}."
        )

    @staticmethod
    def _template_answer(question: str, f: dict) -> str:
        q = question.lower()
        if any(w in q for w in ("busiest", "peak", "rush")):
            return f"The busiest hour was {f['busiest_hour']} with {f['busiest_hour_entries']} entries."
        if any(w in q for w in ("convert", "conversion", "sale", "checkout")):
            c = f["conversion"]
            return (f"{c['visitors']} visitors → {c['revenue_zone_visitors']} reached a revenue "
                    f"zone → {c['completed_billing']} completed billing.")
        if any(w in q for w in ("queue", "wait", "billing", "abandon")):
            return (f"Billing averaged {f['queue_avg_wait_s']}s wait with "
                    f"{round((f['queue_abandonment'] or 0)*100)}% abandonment.")
        if any(w in q for w in ("zone", "shelf", "popular", "engage")):
            if f["top_zones"]:
                z = f["top_zones"][0]
                return f"The most engaged zone is {z['zone']} (avg dwell {z['dwell_s']}s, {z['visits']} visits)."
            return "No zone engagement recorded yet."
        if any(w in q for w in ("anomal", "alert", "unusual", "wrong", "issue")):
            if f["critical_alerts"]:
                return "Critical alerts: " + "; ".join(f["critical_alerts"])
            return f"{f['alerts_total']} alerts total, none critical."
        if any(w in q for w in ("dwell", "stay", "long")):
            return f"Average dwell time is {f['avg_dwell_min']} minutes."
        if any(w in q for w in ("how many", "visitor", "footfall", "people", "count")):
            return f"{f['visitors']} unique visitors; {f['current_occupancy']} currently inside."
        return ("I can answer about footfall, busiest hour, dwell time, zones, queue/billing, "
                "conversion, and anomalies. Try: 'what was the busiest hour?'")
