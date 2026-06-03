"""StoreIQ live operator dashboard (Streamlit).

Reads everything over HTTP from the StoreIQ API (never touches the DB directly),
so it's a true client of the production API surface. Auto-refreshes so you watch
footfall, occupancy, zone heat, queue health, and anomaly alerts evolve as the
pipeline streams.

Run:  streamlit run src/storeiq/dashboard/app.py
Env:  STOREIQ_API_URL (default http://localhost:8000)
"""
from __future__ import annotations

import os
import time

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import requests
import streamlit as st

API = os.getenv("STOREIQ_API_URL", "http://localhost:8000")

st.set_page_config(page_title="StoreIQ", page_icon="🛍️", layout="wide")


def get(path: str, **params):
    try:
        r = requests.get(f"{API}{path}", params=params, timeout=5)
        r.raise_for_status()
        return r.json()
    except Exception as exc:  # surface API issues instead of a blank page
        st.session_state["_api_error"] = f"{path}: {exc}"
        return None


def get_post(path: str, body: dict):
    try:
        r = requests.post(f"{API}{path}", json=body, timeout=30)  # LLM call can be slow
        r.raise_for_status()
        return r.json()
    except Exception as exc:
        st.session_state["_api_error"] = f"{path}: {exc}"
        return None


# ---- sidebar controls -----------------------------------------------------
st.sidebar.title("🛍️ StoreIQ")
st.sidebar.caption("CCTV → events → real-time store intelligence")

health = get("/health")
if not health:
    st.error(f"Cannot reach StoreIQ API at {API}. Start it with:\n\n"
             "`uvicorn storeiq.api.main:app --port 8000`")
    st.stop()

stores = (get("/api/stores") or {}).get("stores", [])
store_opts = ["ALL"] + stores
store_sel = st.sidebar.selectbox("Store", store_opts, index=len(store_opts) - 1)
store_id = None if store_sel == "ALL" else store_sel

refresh = st.sidebar.checkbox("Auto-refresh (5s)", value=True)
bucket = st.sidebar.slider("Footfall bucket (sec)", 60, 1800, 300, step=60)

stats = health.get("pipeline", {})
st.sidebar.metric("Events ingested", stats.get("stored_events", 0))
st.sidebar.caption(f"bus: {stats.get('bus_backend')} · "
                   f"pub {stats.get('published')} / con {stats.get('consumed')}")
st.sidebar.caption(f"API: {API}")
st.sidebar.markdown(f"[⚡ Open the live WebSocket view]({API}/live)")

# live event ticker (latest events streaming in)
st.sidebar.markdown("---")
st.sidebar.subheader("🔴 Live event ticker")
recent = (get("/api/events/recent", store_id=store_id, limit=12) or {}).get("events", [])
_icon = {"entry": "🟢", "exit": "⚪", "zone_entered": "🟣", "zone_exited": "🟪",
         "queue_completed": "🧾", "queue_abandoned": "🚫"}
for ev in recent:
    t = str(ev["ts"])[11:19]
    extra = ev["zone_name"] or ev["camera_id"]
    st.sidebar.caption(f"{_icon.get(ev['event_type'],'•')} `{t}` "
                       f"{ev['event_type']} · {extra}")

# ---- header KPIs ----------------------------------------------------------
ov = get("/api/overview", store_id=store_id) or {}
ff = ov.get("footfall", {})
st.title("Store Intelligence — Live")
st.caption(f"Store **{ov.get('store_id','?')}** · window "
           f"{ov.get('window',{}).get('first_event','?')} → {ov.get('window',{}).get('last_event','?')}")

k = st.columns(6)
k[0].metric("Visitors", ff.get("unique_visitors", 0))
k[1].metric("In store now", ff.get("current_occupancy", 0))
k[2].metric("Avg dwell", f"{(ov.get('avg_dwell_seconds') or 0)/60:.1f} min")
k[3].metric("Zones", ov.get("zones_tracked", 0))
k[4].metric("Queue wait", f"{ov.get('queue',{}).get('avg_wait_seconds') or 0:.0f}s")
ab = ov.get("queue", {}).get("abandonment_rate")
k[5].metric("Abandonment", f"{(ab or 0)*100:.0f}%")

# ---- anomaly banner -------------------------------------------------------
anom = get("/api/anomalies", store_id=store_id) or {"count": 0, "alerts": [], "by_type": {}}
crit = [a for a in anom["alerts"] if a["severity"] == "critical"]
if crit:
    st.error(f"🚨 {len(crit)} CRITICAL alert(s) — " +
             " · ".join(sorted({a['type'] for a in crit})))

(tab_ai, tab_overview, tab_zones, tab_queue, tab_anom,
 tab_compare, tab_trends, tab_quality) = st.tabs(
    ["🤖 Ask StoreIQ", "📈 Footfall", "🗺️ Zones & Heatmap", "🧾 Queue", "🚨 Anomalies",
     "🏬 Compare stores", "📅 Daily trends", "🧹 Data Quality"]
)

# ---- AI insights ----------------------------------------------------------
with tab_ai:
    summ = get("/api/insights/summary", store_id=store_id) or {}
    if summ.get("summary"):
        badge = "🧠 Claude" if summ.get("source") == "llm" else "📋 rule-based"
        st.markdown(f"#### Daily briefing  <span style='font-size:13px;color:#a78bda'>({badge})</span>",
                    unsafe_allow_html=True)
        st.info(summ["summary"])
    st.markdown("#### Ask a question")
    st.caption("e.g. *what was the busiest hour?* · *how is billing doing?* · "
               "*which zone is most popular?* · *any anomalies?*")
    q = st.text_input("Question", key="ai_q", label_visibility="collapsed",
                      placeholder="Ask about footfall, zones, queue, conversion, anomalies…")
    if q:
        ans = get_post("/api/insights/ask", {"question": q, "store_id": store_id})
        if ans:
            badge = "🧠 Claude" if ans.get("source") == "llm" else "📋 rule-based"
            st.success(ans["answer"])
            st.caption(f"answered via {badge}")
    if summ.get("source") == "template":
        st.caption("💡 Set ANTHROPIC_API_KEY (or STOREIQ_ANTHROPIC_KEY) to upgrade "
                   "these answers to Claude. Without a key, StoreIQ answers from the "
                   "computed metrics directly.")

# ---- Footfall -------------------------------------------------------------
with tab_overview:
    series = (get("/api/footfall/timeseries", store_id=store_id, bucket_seconds=bucket) or {}).get("series", [])
    if series:
        df = pd.DataFrame(series)
        df["bucket"] = pd.to_datetime(df["bucket"])
        df["net_occupancy"] = (df["entries"] - df["exits"]).cumsum()
        fig = go.Figure()
        fig.add_bar(x=df["bucket"], y=df["entries"], name="Entries", marker_color="#7c3aed")
        fig.add_bar(x=df["bucket"], y=df["exits"], name="Exits", marker_color="#c4b5fd")
        fig.add_scatter(x=df["bucket"], y=df["net_occupancy"], name="Occupancy",
                        yaxis="y2", line=dict(color="#ef4444", width=2))
        fig.update_layout(
            barmode="group", height=380, margin=dict(t=10),
            yaxis2=dict(title="occupancy", overlaying="y", side="right"),
            legend=dict(orientation="h"),
        )
        st.plotly_chart(fig, use_container_width=True)
    else:
        st.info("No footfall yet — the stream is warming up.")

    c1, c2 = st.columns(2)
    demo = get("/api/demographics", store_id=store_id) or {}
    with c1:
        st.subheader("Gender")
        g = demo.get("by_gender", [])
        if g:
            st.plotly_chart(px.pie(pd.DataFrame(g), names="gender", values="n",
                                   color_discrete_sequence=px.colors.sequential.Purp,
                                   height=300), use_container_width=True)
    with c2:
        st.subheader("Age")
        a = demo.get("by_age_bucket", [])
        if a:
            st.plotly_chart(px.bar(pd.DataFrame(a), x="age_bucket", y="n",
                                   color_discrete_sequence=["#7c3aed"], height=300),
                            use_container_width=True)

# ---- Zones ----------------------------------------------------------------
with tab_zones:
    zones = (get("/api/zones", store_id=store_id) or {}).get("zones", [])
    if zones:
        zdf = pd.DataFrame(zones)
        c1, c2 = st.columns([3, 2])
        with c1:
            st.subheader("Zone engagement (total dwell)")
            st.plotly_chart(
                px.bar(zdf, x="zone_name", y="total_dwell_seconds", color="is_revenue_zone",
                       hover_data=["visits", "unique_visitors", "avg_dwell_seconds"],
                       color_discrete_map={True: "#7c3aed", False: "#cbd5e1"}, height=380),
                use_container_width=True)
        with c2:
            st.subheader("Spatial heatmap")
            frame = st.file_uploader("Optional: a CCTV frame to overlay (PNG/JPG)",
                                     type=["png", "jpg", "jpeg"], key="frame")
            pts = (get("/api/zones/heatmap", store_id=store_id) or {}).get("points", [])
            if pts:
                pdf = pd.DataFrame(pts)
                fig = go.Figure()
                if frame is not None:
                    # overlay hotspots on the real camera frame (image coords)
                    from PIL import Image
                    img = Image.open(frame)
                    fig.add_layout_image(dict(source=img, xref="x", yref="y", x=0, y=0,
                                              sizex=img.width, sizey=img.height,
                                              sizing="stretch", layer="below"))
                    fig.update_xaxes(range=[0, img.width], visible=False)
                    fig.update_yaxes(range=[img.height, 0], visible=False)
                else:
                    fig.update_yaxes(autorange="reversed")
                fig.add_trace(go.Scatter(
                    x=pdf["x"], y=pdf["y"], mode="markers+text",
                    marker=dict(size=pdf["weight"], sizemode="area",
                                sizeref=2.0 * pdf["weight"].max() / (50 ** 2),
                                color=pdf["weight"], colorscale="Plasma", showscale=True,
                                opacity=0.7),
                    text=pdf["zone_name"], textposition="top center",
                    hovertext=pdf["weight"]))
                fig.update_layout(height=380, margin=dict(t=10))
                st.plotly_chart(fig, use_container_width=True)
        st.dataframe(zdf, use_container_width=True, hide_index=True)

# ---- Queue ----------------------------------------------------------------
with tab_queue:
    q = get("/api/queue", store_id=store_id) or {}
    c = st.columns(4)
    c[0].metric("Queue events", q.get("total", 0))
    c[1].metric("Completed", q.get("completed", 0))
    c[2].metric("Abandoned", q.get("abandoned", 0))
    c[3].metric("Max wait", f"{q.get('max_wait_seconds') or 0:.0f}s")
    st.subheader("Conversion funnel")
    conv = (get("/api/conversion", store_id=store_id) or {}).get("funnel", {})
    if conv:
        labels = ["Visitors", "Revenue-zone", "Reached billing", "Completed billing"]
        vals = [conv.get("visitors", 0), conv.get("revenue_zone_visitors", 0),
                conv.get("reached_billing", 0), conv.get("completed_billing", 0)]
        st.plotly_chart(go.Figure(go.Funnel(y=labels, x=vals,
                        marker=dict(color=["#7c3aed", "#9333ea", "#a855f7", "#c084fc"])))
                        .update_layout(height=350, margin=dict(t=10)),
                        use_container_width=True)
    note = (get("/api/conversion", store_id=store_id) or {}).get("note")
    if note:
        st.warning(f"ℹ️ {note}")

# ---- Anomalies ------------------------------------------------------------
with tab_anom:
    st.subheader(f"{anom['count']} active alerts")
    st.write({k: v for k, v in anom.get("by_type", {}).items()})
    sev_color = {"critical": "🔴", "warning": "🟠", "info": "🔵"}
    for a in anom["alerts"][:50]:
        with st.expander(f"{sev_color.get(a['severity'],'•')} [{a['type']}] {a['message']}"):
            st.json(a["evidence"])

# ---- Compare stores -------------------------------------------------------
with tab_compare:
    st.subheader("Side-by-side store comparison")
    rows = []
    for s in stores:
        o = get("/api/overview", store_id=s) or {}
        a = get("/api/anomalies", store_id=s) or {"alerts": []}
        rows.append({
            "store": s,
            "visitors": o.get("footfall", {}).get("unique_visitors", 0),
            "occupancy": o.get("footfall", {}).get("current_occupancy", 0),
            "avg_dwell_min": round((o.get("avg_dwell_seconds") or 0) / 60, 1),
            "queue_wait_s": o.get("queue", {}).get("avg_wait_seconds") or 0,
            "abandonment": o.get("queue", {}).get("abandonment_rate") or 0,
            "critical_alerts": sum(1 for x in a["alerts"] if x["severity"] == "critical"),
        })
    if rows:
        cdf = pd.DataFrame(rows)
        st.dataframe(cdf, use_container_width=True, hide_index=True)
        c1, c2 = st.columns(2)
        c1.plotly_chart(px.bar(cdf, x="store", y="visitors", title="Visitors",
                               color_discrete_sequence=["#7c3aed"], height=320),
                        use_container_width=True)
        c2.plotly_chart(px.bar(cdf, x="store", y="critical_alerts", title="Critical alerts",
                               color_discrete_sequence=["#ef4444"], height=320),
                        use_container_width=True)
    else:
        st.info("Only one store in the stream — load more to compare.")

# ---- Daily trends ---------------------------------------------------------
with tab_trends:
    st.subheader("Footfall & sales by day")
    days = (get("/api/trends/daily", store_id=store_id) or {}).get("days", [])
    if days:
        ddf = pd.DataFrame(days)
        fig = go.Figure()
        fig.add_bar(x=ddf["day"], y=ddf["visitors"], name="Visitors", marker_color="#7c3aed")
        if ddf["revenue"].notna().any():
            fig.add_scatter(x=ddf["day"], y=ddf["revenue"], name="Revenue (₹)",
                            yaxis="y2", line=dict(color="#22c55e", width=2))
            fig.update_layout(yaxis2=dict(title="revenue", overlaying="y", side="right"))
        fig.update_layout(height=380, margin=dict(t=10), legend=dict(orientation="h"))
        st.plotly_chart(fig, use_container_width=True)
        st.dataframe(ddf, use_container_width=True, hide_index=True)
        st.caption("Multi-day persistence: point the API at a DuckDB file "
                   "(STOREIQ_DB) and days accumulate across runs.")
    else:
        st.info("No daily data yet.")

# ---- Data quality ---------------------------------------------------------
with tab_quality:
    dq = get("/api/data-quality", store_id=store_id) or {}
    c = st.columns(4)
    c[0].metric("Total events", dq.get("total_events", 0))
    c[1].metric("Clean rate", f"{(dq.get('clean_rate') or 0)*100:.0f}%")
    c[2].metric("Face-hidden", dq.get("face_hidden", 0))
    c[3].metric("Anonymous", dq.get("anonymous", 0))
    st.caption("Every normalization fix-up (store/camera ID rewrites, coerced "
               "booleans, bad timestamps) is counted here — data quality is "
               "observable, not silently swallowed.")
    st.json(dq)

if refresh:
    time.sleep(5)
    st.rerun()
