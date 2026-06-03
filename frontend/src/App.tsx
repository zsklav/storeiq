import { useEffect, useState } from "react";
import {
  FiUsers, FiUserCheck, FiClock, FiShoppingBag, FiAlertTriangle,
  FiTrendingDown, FiList, FiExternalLink, FiDatabase,
} from "react-icons/fi";
import {
  api, API_BASE, type Overview, type Zone, type Alert, type FootfallPoint,
  type RecentEvent, type Insight,
} from "./api";
import { Kpi } from "./components/ui";
import { FootfallChart } from "./components/FootfallChart";
import { Demographics } from "./components/Demographics";
import { Zones } from "./components/Zones";
import { ConversionFunnel } from "./components/ConversionFunnel";
import { Anomalies } from "./components/Anomalies";
import { AskStoreIQ } from "./components/AskStoreIQ";
import { LiveTicker } from "./components/LiveTicker";

const mins = (s: number | null) => (s ? (s / 60).toFixed(1) : "0");

export default function App() {
  const [stores, setStores] = useState<string[]>([]);
  const [storeId, setStoreId] = useState<string | null>(null);
  const [ov, setOv] = useState<Overview | null>(null);
  const [footfall, setFootfall] = useState<FootfallPoint[]>([]);
  const [demo, setDemo] = useState<{ by_gender: any[]; by_age_bucket: any[] }>({ by_gender: [], by_age_bucket: [] });
  const [zones, setZones] = useState<Zone[]>([]);
  const [anom, setAnom] = useState<{ alerts: Alert[]; by_type: Record<string, number> }>({ alerts: [], by_type: {} });
  const [recent, setRecent] = useState<RecentEvent[]>([]);
  const [summary, setSummary] = useState<Insight | undefined>();
  const [events, setEvents] = useState(0);
  const [online, setOnline] = useState(true);

  useEffect(() => {
    api.stores().then((r) => setStores(r.stores)).catch(() => setOnline(false));
  }, []);

  useEffect(() => {
    let stop = false;
    async function refresh() {
      try {
        const [o, f, d, z, a, r, h] = await Promise.all([
          api.overview(storeId), api.footfall(storeId), api.demographics(storeId),
          api.zones(storeId), api.anomalies(storeId), api.recent(storeId), api.health(),
        ]);
        if (stop) return;
        setOv(o); setFootfall(f.series); setDemo(d); setZones(z.zones);
        setAnom(a); setRecent(r.events); setEvents(h.pipeline?.stored_events ?? 0);
        setOnline(true);
      } catch {
        if (!stop) setOnline(false);
      }
    }
    refresh();
    api.summary(storeId).then(setSummary).catch(() => {});
    const id = setInterval(refresh, 5000);
    return () => { stop = true; clearInterval(id); };
  }, [storeId]);

  const criticals = anom.alerts.filter((a) => a.severity === "critical").length;

  return (
    <div className="min-h-screen px-5 py-6 max-w-[1400px] mx-auto">
      {/* header */}
      <header className="flex flex-wrap items-center justify-between gap-3 mb-6">
        <div className="flex items-center gap-3">
          <div className="bg-brand-600 rounded-xl p-2.5 text-2xl"><FiShoppingBag /></div>
          <div>
            <h1 className="text-2xl font-bold">StoreIQ</h1>
            <p className="text-xs text-brand-300/80">CCTV → real-time store intelligence</p>
          </div>
        </div>
        <div className="flex items-center gap-3">
          <span className={`flex items-center gap-1.5 text-xs ${online ? "text-emerald-400" : "text-red-400"}`}>
            <span className={`w-2 h-2 rounded-full ${online ? "bg-emerald-400 animate-pulse" : "bg-red-400"}`} />
            {online ? "live" : "offline"}
          </span>
          <span className="text-xs text-white/40 flex items-center gap-1"><FiDatabase /> {events} events</span>
          <select value={storeId ?? "ALL"} onChange={(e) => setStoreId(e.target.value === "ALL" ? null : e.target.value)}
                  className="bg-ink-700 border border-ink-500 rounded-lg px-3 py-1.5 text-sm outline-none">
            <option value="ALL">All stores</option>
            {stores.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
          <a href={`${API_BASE}/docs`} target="_blank"
             className="text-xs text-brand-300 flex items-center gap-1 hover:text-brand-200">
            API <FiExternalLink />
          </a>
        </div>
      </header>

      {!online && (
        <div className="bg-red-500/15 border border-red-500/30 rounded-xl p-4 mb-5 text-sm">
          Can't reach the StoreIQ API at <code>{API_BASE}</code>. Start it:
          <code className="ml-1">uvicorn storeiq.api.main:app --port 8000</code>
        </div>
      )}

      {criticals > 0 && (
        <div className="bg-red-500/15 border border-red-500/30 rounded-xl px-4 py-2.5 mb-5 text-sm flex items-center gap-2 text-red-200">
          <FiAlertTriangle /> {criticals} critical alert{criticals > 1 ? "s" : ""} active — see the anomalies panel.
        </div>
      )}

      {/* KPI row */}
      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3 mb-5">
        <Kpi icon={FiUsers} label="Visitors" value={ov?.footfall.unique_visitors ?? "—"} />
        <Kpi icon={FiUserCheck} label="In store now" value={ov?.footfall.current_occupancy ?? "—"} accent="text-emerald-300" />
        <Kpi icon={FiClock} label="Avg dwell (min)" value={mins(ov?.avg_dwell_seconds ?? 0)} />
        <Kpi icon={FiList} label="Queue wait (s)" value={Math.round(ov?.queue.avg_wait_seconds ?? 0)} />
        <Kpi icon={FiTrendingDown} label="Abandonment" value={`${Math.round((ov?.queue.abandonment_rate ?? 0) * 100)}%`} />
        <Kpi icon={FiAlertTriangle} label="Critical alerts" value={criticals} accent={criticals ? "text-red-400" : "text-white"} />
      </div>

      {/* grid */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        {ov && <AskStoreIQ storeId={storeId} summary={summary} />}
        <LiveTicker events={recent} />

        <FootfallChart data={footfall} />
        <Demographics gender={demo.by_gender} age={demo.by_age_bucket} />

        <Zones zones={zones} />
        {ov && <ConversionFunnel overview={ov} />}

        <Anomalies alerts={anom.alerts} byType={anom.by_type} />
        <div className="rounded-2xl bg-ink-700/70 border border-ink-500/60 p-5 text-sm text-white/60">
          <div className="text-brand-300 font-semibold uppercase text-xs mb-2">Data quality</div>
          <p>Clean rate <b className="text-white">{Math.round((ov?.data_quality.clean_rate ?? 0) * 100)}%</b></p>
          <p>Face-hidden <b className="text-white">{ov?.data_quality.face_hidden ?? 0}</b></p>
          <p>Events with fix-ups <b className="text-white">{ov?.data_quality.events_with_warnings ?? 0}</b></p>
          <p className="text-[11px] text-white/35 mt-2">Every store/camera-ID rewrite & coerced field is counted — data quality is observable, not hidden.</p>
        </div>
      </div>

      <footer className="text-center text-xs text-white/30 mt-8">
        StoreIQ · Purplle Tech Challenge 2026 · React + FastAPI · auto-refresh 5s
      </footer>
    </div>
  );
}
