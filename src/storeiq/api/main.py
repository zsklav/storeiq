"""StoreIQ real-time intelligence API (FastAPI).

Serves every analytic + anomaly feed the dashboard and downstream consumers
need, and doubles as the live ingestion gateway: a CV worker (or any producer)
can POST raw events to /api/ingest, which normalizes and publishes them to the
same bus the pipeline consumes. So the API is both the read and the write side
of the system.

On startup it backfills the provided sample instantly (endpoints work with zero
wait) and, if STOREIQ_AUTOPLAY is on, streams a synthetic store-day through the
bus so the dashboard shows live, growing metrics + anomalies.
"""
from __future__ import annotations

import asyncio
import os
import threading
from contextlib import asynccontextmanager
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse

from ..ai.insights import InsightEngine
from ..alerts.dispatcher import build_dispatcher_from_env
from ..analytics.engine import AnalyticsEngine
from ..analytics.store import AnalyticsStore
from ..anomaly.detectors import AnomalyDetector, Severity
from ..config import settings
from ..ingest.normalizer import normalize_event
from ..pipeline import Pipeline
from .security import api_key_guard

STATE: dict[str, Any] = {}


def _alert_loop(stop: threading.Event, interval: float) -> None:
    """Background watcher: periodically scan anomalies and dispatch new ones.

    The dispatcher dedups, so each alert fires exactly once even though we
    re-scan every interval as the live stream produces more data.
    """
    while not stop.wait(interval):
        try:
            alerts = STATE["detector"].scan()
            STATE["dispatcher"].dispatch(alerts)
        except Exception:
            pass  # never let the watcher thread die on a transient error


@asynccontextmanager
async def lifespan(app: FastAPI):
    # In-memory by default: a clean, fast slate per run. Set STOREIQ_DB to persist.
    store = AnalyticsStore(os.getenv("STOREIQ_DB", ":memory:"))
    pipeline = Pipeline(store)
    backfill = pipeline.backfill_sample()
    alert_stop = threading.Event()
    engine = AnalyticsEngine(store)
    detector = AnomalyDetector(store)
    STATE.update(
        store=store,
        engine=engine,
        detector=detector,
        pipeline=pipeline,
        backfill=backfill,
        dispatcher=build_dispatcher_from_env(),
        alert_stop=alert_stop,
        insights=InsightEngine(engine, detector),
    )
    if os.getenv("STOREIQ_AUTOPLAY", "true").lower() in {"1", "true", "yes", "on"}:
        pipeline.start_stream(
            source=os.getenv("STOREIQ_SOURCE", "synthetic"),
            speed=float(os.getenv("STOREIQ_REPLAY_SPEED", "150")),
            burst=os.getenv("STOREIQ_REPLAY_BURST", "false").lower() in {"1", "true", "yes"},
        )
    if os.getenv("STOREIQ_ALERTS_AUTO", "true").lower() in {"1", "true", "yes", "on"}:
        threading.Thread(
            target=_alert_loop, args=(alert_stop, float(os.getenv("STOREIQ_ALERT_INTERVAL", "8"))),
            name="storeiq-alerts", daemon=True,
        ).start()
    yield
    alert_stop.set()
    pipeline.stop()
    store.close()


app = FastAPI(
    title="StoreIQ — Store Intelligence API",
    version="0.1.0",
    description="Real-time CCTV-derived store analytics, anomaly alerts, and conversion intelligence.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
)
# opt-in API-key auth (HTTP only; enforced only if STOREIQ_API_KEY is set)
app.middleware("http")(api_key_guard)


def _engine() -> AnalyticsEngine:
    return STATE["engine"]


def _detector() -> AnomalyDetector:
    return STATE["detector"]


# --------------------------------------------------------------------------- #
# Meta
# --------------------------------------------------------------------------- #
@app.get("/health", tags=["meta"])
def health() -> dict:
    return {"status": "ok", "pipeline": STATE["pipeline"].stats(), "backfill": STATE["backfill"]}


@app.get("/api/stores", tags=["meta"])
def stores() -> dict:
    return {"stores": _engine().stores()}


@app.get("/api/pipeline/stats", tags=["meta"])
def pipeline_stats() -> dict:
    return STATE["pipeline"].stats()


# --------------------------------------------------------------------------- #
# Analytics
# --------------------------------------------------------------------------- #
@app.get("/api/overview", tags=["analytics"])
def overview(store_id: Optional[str] = None) -> dict:
    return _engine().overview(store_id)


@app.get("/api/footfall/timeseries", tags=["analytics"])
def footfall_timeseries(
    store_id: Optional[str] = None,
    bucket_seconds: int = Query(default=settings.rollup_seconds, ge=10, le=3600),
) -> dict:
    return {"series": _engine().footfall_timeseries(store_id, bucket_seconds)}


@app.get("/api/demographics", tags=["analytics"])
def demographics(store_id: Optional[str] = None) -> dict:
    return _engine().demographics(store_id)


@app.get("/api/groups", tags=["analytics"])
def groups(store_id: Optional[str] = None) -> dict:
    return _engine().groups(store_id)


@app.get("/api/dwell", tags=["analytics"])
def dwell(store_id: Optional[str] = None) -> dict:
    return _engine().dwell_summary(store_id)


@app.get("/api/zones", tags=["analytics"])
def zones(store_id: Optional[str] = None) -> dict:
    return {"zones": _engine().zone_engagement(store_id)}


@app.get("/api/zones/heatmap", tags=["analytics"])
def zone_heatmap(store_id: Optional[str] = None) -> dict:
    return {"points": _engine().zone_heatmap(store_id)}


@app.get("/api/queue", tags=["analytics"])
def queue(store_id: Optional[str] = None) -> dict:
    return _engine().queue_analytics(store_id)


@app.get("/api/conversion", tags=["analytics"])
def conversion(store_id: Optional[str] = None) -> dict:
    return _engine().conversion(store_id)


@app.get("/api/data-quality", tags=["analytics"])
def data_quality(store_id: Optional[str] = None) -> dict:
    return _engine().data_quality(store_id)


@app.get("/api/trends/daily", tags=["analytics"])
def daily_trends(store_id: Optional[str] = None) -> dict:
    """Per-day footfall + sales (multi-day persistence via a DuckDB file)."""
    return {"days": _engine().daily_trends(store_id)}


@app.get("/api/events/recent", tags=["analytics"])
def recent_events(store_id: Optional[str] = None,
                  limit: int = Query(default=25, ge=1, le=200)) -> dict:
    """Latest events for the dashboard live ticker."""
    return {"events": _engine().recent_events(store_id, limit)}


# --------------------------------------------------------------------------- #
# Anomalies
# --------------------------------------------------------------------------- #
@app.get("/api/anomalies", tags=["anomalies"])
def anomalies(
    store_id: Optional[str] = None,
    severity: Optional[Severity] = None,
) -> dict:
    alerts = _detector().scan(store_id)
    if severity:
        alerts = [a for a in alerts if a.severity == severity]
    counts: dict[str, int] = {}
    for a in alerts:
        counts[a.type] = counts.get(a.type, 0) + 1
    return {"count": len(alerts), "by_type": counts, "alerts": [a.model_dump() for a in alerts]}


# --------------------------------------------------------------------------- #
# Alerting
# --------------------------------------------------------------------------- #
@app.get("/api/alerts/channels", tags=["alerts"])
def alert_channels() -> dict:
    d = STATE["dispatcher"]
    return {"channels": d.channel_names(), "min_severity": d.min_severity.value}


@app.post("/api/alerts/check", tags=["alerts"])
def alerts_check(store_id: Optional[str] = None) -> dict:
    """Scan current anomalies and dispatch any new ones to configured channels.

    Idempotent: the dispatcher dedups, so repeated calls only fire fresh alerts.
    """
    alerts = STATE["detector"].scan(store_id)
    summary = STATE["dispatcher"].dispatch(alerts)
    return {"channels": STATE["dispatcher"].channel_names(), **summary}


# --------------------------------------------------------------------------- #
# AI / LLM insights
# --------------------------------------------------------------------------- #
@app.get("/api/insights/summary", tags=["ai"])
def insights_summary(store_id: Optional[str] = None) -> dict:
    """Natural-language daily briefing (Claude if a key is set, else template)."""
    return STATE["insights"].daily_summary(store_id)


@app.post("/api/insights/ask", tags=["ai"])
def insights_ask(body: dict) -> dict:
    """Ask a free-text question grounded in the store metrics.

    Body: {"question": "what was the busiest hour?", "store_id": "ST1099"}
    """
    question = (body or {}).get("question", "").strip()
    if not question:
        raise HTTPException(422, "missing 'question'")
    return STATE["insights"].ask(question, (body or {}).get("store_id"))


# --------------------------------------------------------------------------- #
# Live ingestion gateway (CV worker / external producers POST here)
# --------------------------------------------------------------------------- #
@app.post("/api/ingest", tags=["ingest"])
def ingest(raw_event: dict, source: str = "cv") -> dict:
    """Normalize a single raw CV/feed event and publish it to the bus.

    Lets the CV module (or any producer) stream events into the running system
    over HTTP. Returns the normalization result incl. any data-quality warnings.
    """
    event = normalize_event(raw_event, source=source)
    if event is None:
        raise HTTPException(422, "unrecognized event_type; cannot place on pipeline")
    STATE["pipeline"].bus.publish(event)
    STATE["pipeline"].published += 1
    return {
        "accepted": True,
        "event_id": event.event_id,
        "event_type": event.event_type,
        "store_id": event.store_id,
        "warnings": event.ingest_warnings,
    }


# --------------------------------------------------------------------------- #
# Live WebSocket stream + a zero-dependency live page
# --------------------------------------------------------------------------- #
def _live_snapshot(store_id: Optional[str]) -> dict:
    ov = STATE["engine"].overview(store_id)
    alerts = STATE["detector"].scan(store_id)
    return {
        "occupancy": ov["footfall"]["current_occupancy"],
        "visitors": ov["footfall"]["unique_visitors"],
        "avg_dwell_min": round((ov.get("avg_dwell_seconds") or 0) / 60, 1),
        "queue_wait": ov["queue"]["avg_wait_seconds"],
        "events": STATE["pipeline"].stats()["stored_events"],
        "critical": sum(1 for a in alerts if a.severity.value == "critical"),
        "top_alerts": [{"severity": a.severity.value, "type": a.type, "message": a.message}
                       for a in alerts[:5]],
    }


@app.websocket("/ws/live")
async def ws_live(ws: WebSocket, store_id: Optional[str] = None) -> None:
    """Push a live store snapshot every ~2s (occupancy, queue, fresh alerts)."""
    expected = os.getenv("STOREIQ_API_KEY")
    if expected and ws.query_params.get("key") != expected:
        await ws.close(code=1008)  # policy violation
        return
    await ws.accept()
    try:
        while True:
            await ws.send_json(_live_snapshot(store_id))
            await asyncio.sleep(2.0)
    except WebSocketDisconnect:
        return


@app.get("/live", response_class=HTMLResponse, tags=["meta"])
def live_page() -> str:
    """A tiny self-contained page that consumes /ws/live (proves WS end-to-end)."""
    return _LIVE_HTML


_LIVE_HTML = """<!doctype html><html><head><meta charset=utf-8>
<title>StoreIQ Live</title><style>
 body{font-family:system-ui;background:#0f0a1e;color:#eee;margin:0;padding:24px}
 h1{color:#c084fc} .grid{display:flex;gap:16px;flex-wrap:wrap;margin:18px 0}
 .card{background:#1c1430;border:1px solid #3b2d5e;border-radius:12px;padding:18px 22px;min-width:140px}
 .v{font-size:34px;font-weight:700;color:#fff} .l{color:#a78bda;font-size:13px}
 .alert{padding:8px 12px;border-radius:8px;margin:6px 0;background:#2a1d44}
 .critical{border-left:4px solid #ef4444} .warning{border-left:4px solid #f59e0b} .info{border-left:4px solid #3b82f6}
</style></head><body>
<h1>🛍️ StoreIQ — Live</h1><div id=conn class=l>connecting…</div>
<div class=grid>
 <div class=card><div class=v id=occ>–</div><div class=l>In store now</div></div>
 <div class=card><div class=v id=vis>–</div><div class=l>Visitors</div></div>
 <div class=card><div class=v id=dwell>–</div><div class=l>Avg dwell (min)</div></div>
 <div class=card><div class=v id=wait>–</div><div class=l>Queue wait (s)</div></div>
 <div class=card><div class=v id=crit style=color:#ef4444>–</div><div class=l>Critical alerts</div></div>
 <div class=card><div class=v id=ev>–</div><div class=l>Events ingested</div></div>
</div><h3>Latest alerts</h3><div id=alerts></div>
<script>
 const proto = location.protocol==='https:'?'wss':'ws';
 const ws = new WebSocket(`${proto}://${location.host}/ws/live`);
 ws.onopen = ()=>document.getElementById('conn').textContent='● live';
 ws.onclose = ()=>document.getElementById('conn').textContent='○ disconnected';
 ws.onmessage = (e)=>{const d=JSON.parse(e.data);
   occ.textContent=d.occupancy; vis.textContent=d.visitors; dwell.textContent=d.avg_dwell_min;
   wait.textContent=Math.round(d.queue_wait||0); crit.textContent=d.critical; ev.textContent=d.events;
   alerts.innerHTML=d.top_alerts.map(a=>`<div class="alert ${a.severity}"><b>${a.type}</b> — ${a.message}</div>`).join('')||'<div class=l>none</div>';
 };
</script></body></html>"""
