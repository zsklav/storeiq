"""Analytics engine — turns the event log + POS into store intelligence.

Every metric is a SQL query over the DuckDB store. Grouped into the questions a
store operator actually asks:

  footfall    : how many people, when, who (demographics, groups, staff)?
  dwell       : how long do they stay (overall + per zone)?
  zones       : which fixtures pull attention? do revenue zones convert?
  queue       : are we losing people at billing?
  conversion  : footfall -> revenue-zone interest -> billing -> POS sales
  quality     : how dirty was the incoming feed?

All methods return JSON-friendly dicts/lists so the API can pass them straight
through.
"""
from __future__ import annotations

from typing import Optional

from ..config import settings
from .store import AnalyticsStore


def _store_filter(store_id: Optional[str], params: list) -> str:
    if store_id:
        params.append(store_id)
        return "AND store_id = ?"
    return ""


class AnalyticsEngine:
    def __init__(self, store: AnalyticsStore) -> None:
        self.store = store

    # ------------------------------------------------------------------ #
    # Headline overview
    # ------------------------------------------------------------------ #
    def overview(self, store_id: Optional[str] = None) -> dict:
        p: list = []
        sf = _store_filter(store_id, p)
        row = self.store.query(
            f"""
            SELECT
              count(*) FILTER (WHERE event_type='entry')               AS entries,
              count(*) FILTER (WHERE event_type='exit')                AS exits,
              count(DISTINCT id_token) FILTER (WHERE event_type='entry') AS unique_visitors,
              count(*) FILTER (WHERE event_type='entry' AND is_staff)  AS staff_entries,
              count(DISTINCT zone_id)                                   AS zones_tracked,
              max(ts)                                                   AS last_event_ts,
              min(ts)                                                   AS first_event_ts
            FROM events WHERE 1=1 {sf}
            """,
            p,
        )[0]

        occupancy = (row["entries"] or 0) - (row["exits"] or 0)
        dwell = self.dwell_summary(store_id)
        queue = self.queue_analytics(store_id)
        conv = self.conversion(store_id)
        quality = self.data_quality(store_id)

        return {
            "store_id": store_id or "ALL",
            "window": {"first_event": row["first_event_ts"], "last_event": row["last_event_ts"]},
            "footfall": {
                "entries": row["entries"] or 0,
                "exits": row["exits"] or 0,
                "unique_visitors": row["unique_visitors"] or 0,
                "current_occupancy": max(occupancy, 0),
                "staff_entries": row["staff_entries"] or 0,
            },
            "zones_tracked": row["zones_tracked"] or 0,
            "avg_dwell_seconds": dwell["avg_dwell_seconds"],
            "queue": {
                "avg_wait_seconds": queue["avg_wait_seconds"],
                "abandonment_rate": queue["abandonment_rate"],
            },
            "conversion": conv,
            "data_quality": quality,
        }

    # ------------------------------------------------------------------ #
    # Footfall
    # ------------------------------------------------------------------ #
    def footfall_timeseries(self, store_id: Optional[str] = None, bucket_seconds: Optional[int] = None) -> list[dict]:
        n = bucket_seconds or settings.rollup_seconds
        p: list = []
        sf = _store_filter(store_id, p)
        return self.store.query(
            f"""
            SELECT time_bucket(INTERVAL '{int(n)} seconds', ts) AS bucket,
                   count(*) FILTER (WHERE event_type='entry') AS entries,
                   count(*) FILTER (WHERE event_type='exit')  AS exits
            FROM events
            WHERE event_category='footfall' {sf}
            GROUP BY bucket ORDER BY bucket
            """,
            p,
        )

    def demographics(self, store_id: Optional[str] = None) -> dict:
        p: list = []
        sf = _store_filter(store_id, p)
        gender = self.store.query(
            f"""SELECT gender, count(DISTINCT id_token) AS n
                FROM events WHERE event_type='entry' {sf}
                GROUP BY gender ORDER BY n DESC""",
            p,
        )
        p2: list = []
        sf2 = _store_filter(store_id, p2)
        age = self.store.query(
            f"""SELECT coalesce(age_bucket,'unknown') AS age_bucket,
                       count(DISTINCT id_token) AS n
                FROM events WHERE event_type='entry' {sf2}
                GROUP BY age_bucket ORDER BY n DESC""",
            p2,
        )
        return {"by_gender": gender, "by_age_bucket": age}

    def groups(self, store_id: Optional[str] = None) -> dict:
        p: list = []
        sf = _store_filter(store_id, p)
        rows = self.store.query(
            f"""SELECT
                  count(DISTINCT id_token) FILTER (WHERE group_id IS NOT NULL) AS in_groups,
                  count(DISTINCT id_token) FILTER (WHERE group_id IS NULL)     AS solo,
                  count(DISTINCT group_id)                                     AS n_groups,
                  avg(group_size)                                              AS avg_group_size
                FROM events WHERE event_type='entry' {sf}""",
            p,
        )[0]
        return rows

    # ------------------------------------------------------------------ #
    # Dwell time (entry -> exit pairing by id_token)
    # ------------------------------------------------------------------ #
    def dwell_summary(self, store_id: Optional[str] = None) -> dict:
        p: list = []
        sf = _store_filter(store_id, p)
        row = self.store.query(
            f"""
            WITH visits AS (
              SELECT id_token,
                     min(ts) FILTER (WHERE event_type='entry') AS entry_ts,
                     max(ts) FILTER (WHERE event_type='exit')  AS exit_ts
              FROM events WHERE event_category='footfall' {sf}
              GROUP BY id_token
            )
            SELECT
              count(*) FILTER (WHERE entry_ts IS NOT NULL AND exit_ts IS NOT NULL) AS completed_visits,
              count(*) FILTER (WHERE entry_ts IS NOT NULL AND exit_ts IS NULL)     AS still_inside,
              avg(date_diff('second', entry_ts, exit_ts))
                  FILTER (WHERE exit_ts IS NOT NULL AND exit_ts >= entry_ts)       AS avg_dwell_seconds,
              median(date_diff('second', entry_ts, exit_ts))
                  FILTER (WHERE exit_ts IS NOT NULL AND exit_ts >= entry_ts)       AS median_dwell_seconds,
              quantile_cont(date_diff('second', entry_ts, exit_ts), 0.9)
                  FILTER (WHERE exit_ts IS NOT NULL AND exit_ts >= entry_ts)       AS p90_dwell_seconds
            FROM visits
            """,
            p,
        )[0]
        for k in ("avg_dwell_seconds", "median_dwell_seconds", "p90_dwell_seconds"):
            row[k] = round(row[k], 1) if row[k] is not None else None
        return row

    # ------------------------------------------------------------------ #
    # Zones
    # ------------------------------------------------------------------ #
    def zone_engagement(self, store_id: Optional[str] = None) -> list[dict]:
        p: list = []
        sf = _store_filter(store_id, p)
        return self.store.query(
            f"""
            WITH zvisits AS (
              SELECT zone_id, any_value(zone_name) AS zone_name,
                     any_value(zone_type) AS zone_type,
                     any_value(is_revenue_zone) AS is_revenue_zone,
                     track_id,
                     min(ts) FILTER (WHERE event_type='zone_entered') AS en,
                     max(ts) FILTER (WHERE event_type='zone_exited')  AS ex
              FROM events WHERE event_category='zone' {sf}
              GROUP BY zone_id, track_id
            )
            SELECT zone_id, zone_name, zone_type, is_revenue_zone,
                   count(*)                          AS visits,
                   count(DISTINCT track_id)          AS unique_visitors,
                   round(avg(date_diff('second', en, ex))
                       FILTER (WHERE ex IS NOT NULL AND ex >= en), 1) AS avg_dwell_seconds,
                   round(sum(date_diff('second', en, ex))
                       FILTER (WHERE ex IS NOT NULL AND ex >= en), 1) AS total_dwell_seconds
            FROM zvisits
            GROUP BY zone_id, zone_name, zone_type, is_revenue_zone
            ORDER BY total_dwell_seconds DESC NULLS LAST
            """,
            p,
        )

    def zone_heatmap(self, store_id: Optional[str] = None) -> list[dict]:
        """Hotspot points for a spatial heatmap overlay."""
        p: list = []
        sf = _store_filter(store_id, p)
        return self.store.query(
            f"""SELECT zone_id, any_value(zone_name) AS zone_name,
                       round(avg(hotspot_x),1) AS x, round(avg(hotspot_y),1) AS y,
                       count(*) AS weight
                FROM events
                WHERE event_category='zone' AND hotspot_x IS NOT NULL {sf}
                GROUP BY zone_id""",
            p,
        )

    # ------------------------------------------------------------------ #
    # Queue / billing
    # ------------------------------------------------------------------ #
    def queue_analytics(self, store_id: Optional[str] = None) -> dict:
        p: list = []
        sf = _store_filter(store_id, p)
        row = self.store.query(
            f"""SELECT
                  count(*)                                       AS total,
                  count(*) FILTER (WHERE abandoned)              AS abandoned,
                  count(*) FILTER (WHERE NOT abandoned)          AS completed,
                  round(avg(wait_seconds), 1)                    AS avg_wait_seconds,
                  max(wait_seconds)                              AS max_wait_seconds,
                  round(avg(queue_position), 1)                  AS avg_join_position
                FROM events WHERE event_category='queue' {sf}""",
            p,
        )[0]
        total = row["total"] or 0
        row["abandonment_rate"] = round((row["abandoned"] or 0) / total, 3) if total else None
        return row

    # ------------------------------------------------------------------ #
    # Conversion funnel (footfall -> interest -> billing -> sales)
    # ------------------------------------------------------------------ #
    def conversion(self, store_id: Optional[str] = None) -> dict:
        p: list = []
        sf = _store_filter(store_id, p)
        funnel = self.store.query(
            f"""SELECT
                  count(DISTINCT id_token) FILTER (WHERE event_type='entry')                      AS visitors,
                  count(DISTINCT track_id) FILTER (WHERE event_category='zone' AND is_revenue_zone) AS revenue_zone_visitors,
                  count(DISTINCT track_id) FILTER (WHERE event_type IN ('queue_completed','queue_abandoned')) AS reached_billing,
                  count(DISTINCT track_id) FILTER (WHERE event_type='queue_completed')             AS completed_billing
                FROM events WHERE 1=1 {sf}""",
            p,
        )[0]

        # POS side — note the store-mismatch reality: the sample event store
        # (ST1076) and the sample POS store (ST1008) differ, so a strict join
        # yields zero. We surface BOTH the per-store join and the global POS so
        # the gap is explicit, not a silent zero.
        pp: list = []
        psf = _store_filter(store_id, pp)
        pos = self.store.query(
            f"""SELECT count(DISTINCT order_id) AS orders,
                       round(sum(total_amount) FILTER (WHERE NOT is_zero_value),2) AS revenue,
                       count(DISTINCT store_id) AS pos_stores
                FROM pos WHERE 1=1 {psf}""",
            pp,
        )[0]

        visitors = funnel["visitors"] or 0
        orders = pos["orders"] or 0
        store_match = bool(self.store.scalar(
            "SELECT count(*) FROM pos WHERE store_id IN (SELECT DISTINCT store_id FROM events)"
        ))
        return {
            "funnel": {
                "visitors": visitors,
                "revenue_zone_visitors": funnel["revenue_zone_visitors"] or 0,
                "reached_billing": funnel["reached_billing"] or 0,
                "completed_billing": funnel["completed_billing"] or 0,
                "pos_orders": orders,
            },
            "revenue": pos["revenue"],
            "visit_to_billing_rate": round((funnel["completed_billing"] or 0) / visitors, 3) if visitors else None,
            "pos_join_available": store_match,
            "note": None if store_match else (
                "Sample POS store(s) do not overlap with event store(s); "
                "POS metrics shown globally. Visit->sale conversion needs a shared store_id."
            ),
        }

    # ------------------------------------------------------------------ #
    # Data quality (observability of the dirty feed)
    # ------------------------------------------------------------------ #
    def data_quality(self, store_id: Optional[str] = None) -> dict:
        p: list = []
        sf = _store_filter(store_id, p)
        row = self.store.query(
            f"""SELECT count(*) AS total_events,
                       count(*) FILTER (WHERE n_warnings > 0) AS events_with_warnings,
                       sum(n_warnings) AS total_warnings,
                       count(*) FILTER (WHERE is_face_hidden) AS face_hidden,
                       count(*) FILTER (WHERE id_token IS NULL AND track_id IS NULL) AS anonymous
                FROM events WHERE 1=1 {sf}""",
            p,
        )[0]
        total = row["total_events"] or 0
        row["clean_rate"] = round(1 - (row["events_with_warnings"] or 0) / total, 3) if total else None
        return row

    def stores(self) -> list[str]:
        return [r["store_id"] for r in self.store.query(
            "SELECT DISTINCT store_id FROM events ORDER BY store_id"
        )]

    def recent_events(self, store_id: Optional[str] = None, limit: int = 25) -> list[dict]:
        """Latest events for a live ticker."""
        p: list = []
        sf = _store_filter(store_id, p)
        p.append(int(limit))
        return self.store.query(
            f"""SELECT ts, event_type, store_id, camera_id,
                       coalesce(zone_name, '') AS zone_name,
                       coalesce(gender,'U') AS gender, coalesce(age_bucket,'') AS age_bucket
                FROM events WHERE 1=1 {sf}
                ORDER BY ts DESC LIMIT ?""",
            p,
        )

    # ------------------------------------------------------------------ #
    # Multi-day trends (needs a persistent DuckDB file accumulating days)
    # ------------------------------------------------------------------ #
    def daily_trends(self, store_id: Optional[str] = None) -> list[dict]:
        """Per-day footfall + sales, so trends across days are queryable.

        Joins the CV side (entries/visitors) to the POS side (orders/revenue) by
        calendar date. With the sample's store mismatch the POS columns may be
        zero for event-only days — surfaced honestly, not hidden.
        """
        p: list = []
        sf = _store_filter(store_id, p)
        footfall = self.store.query(
            f"""SELECT CAST(ts AS DATE) AS day,
                       count(*) FILTER (WHERE event_type='entry')      AS entries,
                       count(DISTINCT id_token) FILTER (WHERE event_type='entry') AS visitors
                FROM events WHERE 1=1 {sf}
                GROUP BY day ORDER BY day""",
            p,
        )
        pp: list = []
        psf = _store_filter(store_id, pp)
        pos = {
            r["day"]: r for r in self.store.query(
                f"""SELECT CAST(ordered_at AS DATE) AS day,
                           count(DISTINCT order_id) AS orders,
                           round(sum(total_amount) FILTER (WHERE NOT is_zero_value), 2) AS revenue
                    FROM pos WHERE 1=1 {psf}
                    GROUP BY day""",
                pp,
            )
        }
        out = []
        for row in footfall:
            day = row["day"]
            pos_row = pos.get(day, {})
            out.append({
                "day": str(day),
                "entries": row["entries"],
                "visitors": row["visitors"],
                "orders": pos_row.get("orders", 0),
                "revenue": pos_row.get("revenue"),
            })
        return out
