# 🛍️ StoreIQ — AI-Powered Store Intelligence System

> Purplle Tech Challenge 2026 · Round 2 · Solo submission
>
> Raw CCTV → a normalized event stream → real-time store analytics, anomaly
> alerts, conversion intelligence, production APIs, and a live dashboard.

StoreIQ turns a retail store's camera feeds into decisions a manager can act on
*right now*: how many people are inside, which shelves pull attention, whether
the billing queue is bleeding customers, and whether anything unusual is
happening — tied back to actual POS revenue.

---

## TL;DR — run the whole thing in 60 seconds

```bash
python3.13 -m venv .venv && source .venv/bin/activate
pip install -e .

# terminal 1 — API + live event stream (synthetic store-day, no GPU needed)
uvicorn storeiq.api.main:app --port 8000

# terminal 2 — live dashboard
STOREIQ_API_URL=http://localhost:8000 streamlit run src/storeiq/dashboard/app.py
```

Open the dashboard, watch footfall/occupancy/queue/anomalies update live. Or hit
the API directly: <http://localhost:8000/docs>.

No camera, no GPU, no Kafka, no cloud required to evaluate it. *(How — see
[Design decisions](#design-decisions--trade-offs).)*

---

## What the challenge actually asked for — and where it lives

| Requirement | StoreIQ component |
|---|---|
| Detection & tracking pipeline | [`cv/detector.py`](src/storeiq/cv/detector.py) — YOLOv8 + ByteTrack → events |
| Event schema design | [`schemas/events.py`](src/storeiq/schemas/events.py) — one canonical envelope |
| Event streaming | [`streaming/bus.py`](src/storeiq/streaming/bus.py) — in-memory / Redis Streams |
| Real-time analytics | [`analytics/engine.py`](src/storeiq/analytics/engine.py) — DuckDB OLAP |
| Anomaly detection | [`anomaly/detectors.py`](src/storeiq/anomaly/detectors.py) — rules + IsolationForest |
| Production-grade APIs | [`api/main.py`](src/storeiq/api/main.py) — FastAPI + OpenAPI |
| Live dashboard | [`dashboard/app.py`](src/storeiq/dashboard/app.py) — Streamlit |
| Imperfect / raw data handling | [`ingest/normalizer.py`](src/storeiq/ingest/normalizer.py) — the contract boundary |

---

## Architecture

```
                  ┌─────────────────────────────────────────────┐
  RAW CCTV  ─────▶│  CV frontend: YOLOv8 (persons) + ByteTrack    │
  (video)         │  + zone polygons  → raw events                │
                  └───────────────┬─────────────────────────────-┘
                                  │  (same schema as the provided feed)
  provided feed ───┐              │
  sample_events    │   ┌──────────▼───────────┐   the ONE place that knows
  .jsonl (replay)  ├──▶│  NORMALIZER          │   the feed is messy:
                   │   │  3 schemas → 1 model │   • store_code vs store_id
  synthetic   ─────┘   │  + data-quality flags│   • cam1 / CAM2 / PURPLLE…CAM6
  store-day            └──────────┬───────────┘   • "Yes"/"No" booleans, nulls
                                  │  CanonicalEvent
                          ┌───────▼────────┐
                          │   EVENT BUS    │  publish / consumer-group read
                          │ memory │ Redis │  (Kafka-shaped interface)
                          └───────┬────────┘
                                  │
                       ┌──────────▼──────────┐
                       │  ANALYTICS STORE     │  DuckDB (columnar OLAP)
                       │  events + POS        │
                       └───┬─────────────┬────┘
              ┌────────────▼───┐    ┌────▼─────────────┐
              │ ANALYTICS ENGINE│    │ ANOMALY DETECTOR │
              │ footfall/dwell/ │    │ rules + Isolation│
              │ zones/queue/conv│    │ Forest           │
              └────────┬────────┘    └────────┬─────────┘
                       │      FastAPI          │
                       └───────────┬───────────┘
                                   │  HTTP / OpenAPI
                        ┌──────────▼──────────┐
                        │  Streamlit dashboard │
                        │  + any API consumer  │
                        └─────────────────────-┘
```

Data flows one way; every stage speaks `CanonicalEvent`. Swap the *source* (CV /
replay / synthetic) or the *transport* (memory / Redis / Kafka) and nothing
downstream changes — that decoupling is the whole point.

---

## Design decisions & trade-offs

The challenge grades *how you think* as much as what you build. The non-obvious calls:

**1. Normalize at one boundary; everything downstream is clean.**
The raw feed has three field-naming conventions (`store_code` vs `store_id`,
`event_timestamp` vs `event_time`, `gender_pred` vs `gender`), two identity
spaces (`id_token` re-ID tokens vs per-camera `track_id`), string booleans
(`"Yes"`/`"No"`), and inconsistent IDs (`store_1076` vs `ST1076`,
`cam1` vs `PURPLLE_MUM_1076_CAM6`). Rather than smear that mess across the
codebase, **one normalizer** maps it onto a single `CanonicalEvent` and **records
every fix-up in `ingest_warnings`** so data quality is *observable*, not silently
swallowed. Rule: never drop a person for a missing field — degrade (unknown
gender, null age) and flag. A dropped visitor is an undercount; a flagged one
still counts.

**2. Stream behind a 2-method interface, not "just Kafka".**
The pipeline only needs *publish* + *consumer-group read*. Coding to that small
interface means the demo runs with **zero infrastructure** (in-memory bus) while
production swaps to **Redis Streams** — or Kafka, which is the same shape
(append-only log + consumer groups + acks). I proved the streaming *pattern*
end-to-end instead of spending the hackathon on broker ops. `docker-compose`
ships the Redis path.

**3. DuckDB for analytics.**
The workload is OLAP — group-bys and window functions over an append-only event
log joined to POS. DuckDB is embedded (zero setup), columnar (fast on exactly
these scans), and speaks real SQL, so the same queries target ClickHouse/Postgres
in production. It let me ship correct analytics now without standing up a
warehouse.

**4. The killer feature: footfall → revenue-zone interest → billing → POS.**
Most "store CV" projects stop at counting people. StoreIQ joins the CV funnel to
**actual POS transactions** to compute conversion. And it's *honest* about the
sample's reality — the event store (`ST1076`) and POS store (`ST1008`) don't
overlap, so a naive join would silently read zero. The conversion endpoint
detects the mismatch and **says so** instead of lying with a confident `0`.

**5. Two anomaly strategies, because anomalies aren't one thing.**
Rule-based detectors (after-hours, crowding, loitering, billing meltdown) are
*explainable* — each alert states exactly why it fired, which is what earns an
operator's trust. An unsupervised IsolationForest on footfall-per-bucket catches
spikes/drops no rule anticipated. Thresholds live in [`config.py`](src/storeiq/config.py)
so they're tunable per store (e.g. the loiter threshold is 15 min — long enough
to clear normal beauty-store browsing and avoid alarm fatigue).

**6. The system runs without the raw videos.**
The videos didn't finish downloading during the event, and the box has no GPU —
so StoreIQ is built to run on the **event stream** (the CV pipeline's output),
with CV as a *pluggable* frontend that emits the identical schema. A
[synthetic store-day generator](src/storeiq/ingest/synthetic.py) produces a
realistic 1,300+ event day (with embedded anomalies) in the raw feed format, so
analytics, anomalies, and the dashboard are fully demonstrable today and real
footage slots in unchanged.

---

## Handling the messy data (worked examples)

| Raw input | Problem | StoreIQ result |
|---|---|---|
| `"store_code": "store_1076"` & `"store_id": "ST1076"` | two field names, two formats | both → `ST1076`, warning logged |
| `"camera_id": "PURPLLE_MUM_1076_CAM6"` | location-prefixed | → `CAM6`, raw kept for audit |
| `"is_revenue_zone": "Yes"` | string boolean | → `true` |
| `"gender_pred": null` | missing attribute | → `Gender.U` (kept, not dropped) |
| `"queue_served_ts": null` (abandoned) | legitimate null | preserved; abandonment math handles it |
| POS `total_amount`: `0`, `0.8`, `1` | free gifts / samples | kept, flagged `is_zero_value`; excluded from revenue |
| events=`ST1076`, POS=`ST1008` | non-overlapping stores | conversion flags `pos_join_available=false` + explains |

Run `GET /api/data-quality` for the live clean-rate and a count of every fix-up.

---

## Anomaly catalog

| Type | Strategy | Severity logic |
|---|---|---|
| `after_hours_entry` | rule (outside open hours) | CRITICAL if face-hidden, else WARNING |
| `zone_crowding` | rule (>N arrivals / 60s in a zone) | CRITICAL above 2× cap |
| `loitering` | rule (dwell > 15 min) | escalates with duration |
| `billing_meltdown` | rule (abandonment ≥30% or wait ≥120s) | CRITICAL on high abandonment |
| `footfall_anomaly` | IsolationForest (z-score fallback) | WARNING |

---

## Beyond the brief — added features

Four capabilities built on top of the core pipeline:

**1. Real-time alerting** ([`alerts/`](src/storeiq/alerts/)) — anomalies are
*pushed*, not just polled. A dispatcher filters by severity, **dedups** (each
alert fires once), and routes to pluggable channels: console, Slack, generic
webhook, email (SMTP). A background watcher in the API auto-dispatches new
alerts as the live stream produces them. Channels are opt-in via env.

**2. Production hardening** — opt-in **API-key auth** (HTTP middleware, so it
never touches WebSockets), a **WebSocket live stream** (`/ws/live`) with a
zero-dependency live page at `/live`, **GitHub Actions CI** running the suite on
every push, and **multi-day persistence** (`/api/trends/daily` over a DuckDB
file).

**3. Richer dashboard** — multi-store comparison, daily-trend charts, a spatial
heatmap you can overlay on a real CCTV frame (upload), a live event ticker, and
a link to the WebSocket view.

**4. AI/LLM insights** ([`ai/`](src/storeiq/ai/)) — a natural-language layer:
an auto daily **store briefing** and free-text **Q&A** ("what was the busiest
hour?"). It's *grounded* — metrics are computed from DuckDB and passed as facts,
so the model phrases numbers it can't invent. Uses **Claude** when
`ANTHROPIC_API_KEY` is set (with prompt caching), and falls back to deterministic
template/keyword answers otherwise — every response is tagged `llm` or `template`.

---

## API reference (`/docs` for live OpenAPI)

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | status + pipeline stats |
| GET | `/api/stores` | known stores |
| GET | `/api/overview` | headline KPIs (footfall, dwell, queue, conversion, quality) |
| GET | `/api/footfall/timeseries` | entries/exits/occupancy over time |
| GET | `/api/demographics` | gender + age distribution |
| GET | `/api/groups` | solo vs group shoppers |
| GET | `/api/dwell` | avg / median / p90 dwell |
| GET | `/api/zones` | per-zone engagement + dwell |
| GET | `/api/zones/heatmap` | spatial hotspot points |
| GET | `/api/queue` | wait, abandonment, positions |
| GET | `/api/conversion` | footfall → POS funnel |
| GET | `/api/anomalies` | active alerts (filter by `severity`) |
| GET | `/api/data-quality` | clean rate + fix-up counts |
| GET | `/api/trends/daily` | per-day footfall + sales (multi-day) |
| GET | `/api/events/recent` | latest events (live ticker) |
| POST | `/api/alerts/check` | scan + dispatch new alerts to channels |
| GET | `/api/alerts/channels` | configured alert channels |
| GET | `/api/insights/summary` | 🤖 NL daily briefing (Claude or template) |
| POST | `/api/insights/ask` | 🤖 free-text Q&A grounded in metrics |
| POST | `/api/ingest` | **live ingestion gateway** — CV/producers POST raw events |
| WS  | `/ws/live` | live snapshot push (also see the `/live` page) |

All GETs accept an optional `?store_id=` filter.

---

## Running it

### Local (zero infra)
```bash
pip install -e .
uvicorn storeiq.api.main:app --port 8000          # API + autoplay stream
streamlit run src/storeiq/dashboard/app.py         # dashboard
```

### Pipeline CLI
```bash
python scripts/run_pipeline.py --source synthetic --speed 300 --summary
python scripts/gen_synthetic.py --visitors 300 --out data/samples/synthetic_events.jsonl
```

### Production-shaped (Redis Streams via Docker)
```bash
docker compose up        # redis + api + dashboard
# or, point the API at your own Redis:
STOREIQ_BUS=redis STOREIQ_REDIS_URL=redis://host:6379/0 uvicorn storeiq.api.main:app
```

### With real CCTV (optional CV stack)
```bash
pip install ultralytics opencv-python-headless    # see docs/CV.md
python scripts/run_cv.py --video data/raw/store.mp4 \
    --zones config/zones.example.json --api http://localhost:8000
```

### Tests
```bash
pytest -q        # 20 tests: normalizer, analytics, anomalies, API
```

---

## Configuration

Everything is env-driven (12-factor) with safe defaults — see
[`config.py`](src/storeiq/config.py). Key knobs: `STOREIQ_BUS` (`memory`|`redis`),
`STOREIQ_SOURCE` (`synthetic`|`replay`), `STOREIQ_REPLAY_SPEED`,
`STOREIQ_AUTOPLAY`, plus per-store anomaly thresholds.

---

## Project structure

```
src/storeiq/
  schemas/      canonical event + POS models (Pydantic)
  ingest/       normalizer · POS loader · JSONL replayer · synthetic generator
  streaming/    event bus (in-memory + Redis Streams)
  analytics/    DuckDB store + analytics engine
  anomaly/      rule-based + statistical detectors
  alerts/       channels (console/slack/webhook/email) + dispatcher
  ai/           LLM insights — daily summary + grounded Q&A
  cv/           YOLOv8 + ByteTrack frontend + zone geometry (optional)
  api/          FastAPI app (read + live-ingest + ws + auth)
  dashboard/    Streamlit live dashboard
  pipeline.py   source → bus → consumer → store wiring
scripts/        run_pipeline · gen_synthetic · run_cv
tests/          pytest suite
docs/           CV.md, architecture notes
```

---

## AI-assisted engineering

Per the challenge's encouragement of AI tools: I used an AI pair to accelerate
boilerplate (SQL scaffolding, Pydantic models, docstrings) and to pressure-test
design choices — but the **architecture, the schema-drift handling, the honest
POS-mismatch behavior, and the trade-offs above are deliberate engineering
decisions**, each justified here and verified by the test suite against the real
sample data.

---

## Honest limitations

- **Soft biometrics from CV**: a person detector gives position + track, not
  gender/age. The CV path emits those as unknown; a FairFace-style model slots in
  at the documented hook. The pipeline already handles unknowns gracefully.
- **Identity linking**: `id_token` (cross-camera re-ID) and `track_id` (per-camera)
  are different ID spaces; joining them needs a re-ID step I don't fake.
- **DuckDB single-writer**: fine for one box; production fans out to Redis +
  ClickHouse/Postgres (the abstraction is already in place).
- **POS↔events store mismatch** in the sample means visit→sale conversion is
  reported, with the gap flagged rather than hidden.
