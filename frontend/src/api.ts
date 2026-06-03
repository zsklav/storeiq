// Thin typed client for the StoreIQ FastAPI backend.
// CORS is open on the API, so the browser can call it directly.

export const API_BASE =
  (import.meta as any).env?.VITE_API_URL ?? "http://localhost:8000";

async function get<T>(path: string): Promise<T> {
  const r = await fetch(`${API_BASE}${path}`);
  if (!r.ok) throw new Error(`${path}: ${r.status}`);
  return r.json();
}

async function post<T>(path: string, body: unknown): Promise<T> {
  const r = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!r.ok) throw new Error(`${path}: ${r.status}`);
  return r.json();
}

const q = (storeId?: string | null) =>
  storeId && storeId !== "ALL" ? `?store_id=${encodeURIComponent(storeId)}` : "";

// ---- types ----------------------------------------------------------------
export interface Overview {
  store_id: string;
  window: { first_event: string; last_event: string };
  footfall: {
    entries: number; exits: number; unique_visitors: number;
    current_occupancy: number; staff_entries: number;
  };
  zones_tracked: number;
  avg_dwell_seconds: number | null;
  queue: { avg_wait_seconds: number | null; abandonment_rate: number | null };
  conversion: {
    funnel: {
      visitors: number; revenue_zone_visitors: number;
      reached_billing: number; completed_billing: number; pos_orders: number;
    };
    revenue: number | null; pos_join_available: boolean; note: string | null;
  };
  data_quality: {
    total_events: number; events_with_warnings: number;
    clean_rate: number | null; face_hidden: number; anonymous: number;
  };
}
export interface Zone {
  zone_id: string; zone_name: string; zone_type: string;
  is_revenue_zone: boolean; visits: number; unique_visitors: number;
  avg_dwell_seconds: number | null; total_dwell_seconds: number | null;
}
export interface Alert {
  alert_id: string; type: string; severity: "critical" | "warning" | "info";
  store_id: string | null; zone_id: string | null; at: string | null;
  message: string; evidence: Record<string, unknown>;
}
export interface FootfallPoint { bucket: string; entries: number; exits: number; }
export interface RecentEvent {
  ts: string; event_type: string; store_id: string;
  camera_id: string; zone_name: string; gender: string; age_bucket: string;
}
export interface Insight { summary?: string; answer?: string; source: "llm" | "template"; }

// ---- endpoints ------------------------------------------------------------
export const api = {
  health: () => get<any>("/health"),
  stores: () => get<{ stores: string[] }>("/api/stores"),
  overview: (s?: string | null) => get<Overview>(`/api/overview${q(s)}`),
  footfall: (s?: string | null, bucket = 300) =>
    get<{ series: FootfallPoint[] }>(`/api/footfall/timeseries${q(s)}${q(s) ? "&" : "?"}bucket_seconds=${bucket}`),
  demographics: (s?: string | null) =>
    get<{ by_gender: { gender: string; n: number }[]; by_age_bucket: { age_bucket: string; n: number }[] }>(`/api/demographics${q(s)}`),
  zones: (s?: string | null) => get<{ zones: Zone[] }>(`/api/zones${q(s)}`),
  queue: (s?: string | null) => get<any>(`/api/queue${q(s)}`),
  anomalies: (s?: string | null) =>
    get<{ count: number; by_type: Record<string, number>; alerts: Alert[] }>(`/api/anomalies${q(s)}`),
  recent: (s?: string | null, limit = 14) =>
    get<{ events: RecentEvent[] }>(`/api/events/recent${q(s)}${q(s) ? "&" : "?"}limit=${limit}`),
  summary: (s?: string | null) => get<Insight>(`/api/insights/summary${q(s)}`),
  ask: (question: string, store_id?: string | null) =>
    post<Insight>("/api/insights/ask", { question, store_id: store_id === "ALL" ? null : store_id }),
};
