"""Synthetic store-day generator.

The provided sample is 13 events — enough to validate schemas, too thin to demo
analytics/anomalies or to load-test streaming. This generates a realistic
store-day in the EXACT raw feed schema (store_code vs store_id, cam1 vs
CAM2 vs PURPLLE_..._CAM6, "Yes"/"No" booleans) so it also exercises the
normalizer the same way real CV output would.

It deliberately embeds operational anomalies so the detector has real signal:
  - after-hours entries (store shut)
  - a crowding burst in one zone
  - loiterers (very long dwell)
  - a billing meltdown window (long waits + abandonment spike)

Everything is tagged source="synthetic" downstream; this is demo/load data, not
a claim of real footage.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta
from typing import Any, Iterator

# Deterministic by default so demos/tests are reproducible.
_GENDERS = (["F"] * 55) + (["M"] * 43) + ([None] * 2)  # beauty store skews F; some unknown
_AGE_BUCKETS = [("18-24", 22), ("25-34", 40), ("35-44", 24), ("45-54", 10), ("55+", 4)]

ZONES = [
    ("PURPLLE_MUM_1099_Z01", "Left Shelf", "SHELF", "Yes"),
    ("PURPLLE_MUM_1099_Z02", "Center Display", "DISPLAY", "Yes"),
    ("PURPLLE_MUM_1099_Z03", "Lipstick Aisle", "SHELF", "Yes"),
    ("PURPLLE_MUM_1099_Z04", "Skincare Wall", "SHELF", "Yes"),
    ("PURPLLE_MUM_1099_Z05", "Fragrance Counter", "DISPLAY", "Yes"),
    ("PURPLLE_MUM_1099_Z06", "Entrance Promo", "DISPLAY", "No"),
]
BILLING_ZONE = ("PURPLLE_MUM_1099_Z_BILLING_01", "Billing Counter Queue", "BILLING", "Yes")


def _weighted(pairs):
    vals, weights = zip(*pairs)
    return random.choices(vals, weights=weights, k=1)[0]


def _age_for_bucket(b: str) -> int:
    lo = {"18-24": 18, "25-34": 25, "35-44": 35, "45-54": 45, "55+": 55}[b]
    hi = {"18-24": 24, "25-34": 34, "35-44": 44, "45-54": 54, "55+": 68}[b]
    return random.randint(lo, hi)


def generate_store_day(
    store_num: int = 1099,
    n_visitors: int = 220,
    day: str = "2026-03-10",
    seed: int = 7,
) -> list[dict[str, Any]]:
    random.seed(seed)
    base = datetime.fromisoformat(f"{day}T00:00:00")
    store_code = f"store_{store_num}"
    store_id = f"ST{store_num}"
    events: list[dict[str, Any]] = []

    tok = 70000
    trk = 200

    def arrival_minute() -> int:
        # bimodal footfall: lunch (12-14) + evening (18-21) peaks, store 9-22
        peak = random.choices(["lunch", "evening", "off"], weights=[30, 50, 20])[0]
        if peak == "lunch":
            h = random.choices([11, 12, 13, 14], weights=[1, 3, 3, 2])[0]
        elif peak == "evening":
            h = random.choices([17, 18, 19, 20, 21], weights=[2, 4, 5, 4, 2])[0]
        else:
            h = random.randint(9, 21)
        return h * 60 + random.randint(0, 59)

    group_pool: list[str] = []
    for i in range(n_visitors):
        tok += 1
        trk += 1
        id_token = f"ID_{tok}"
        track_id = trk
        gender = random.choice(_GENDERS)
        age_bucket = _weighted(_AGE_BUCKETS)
        age = _age_for_bucket(age_bucket)
        is_staff = i < 4  # a handful of staff
        face_hidden = random.random() < 0.05

        # grouping: ~18% of visitors share a group_id with the previous one
        group_id = None
        group_size = None
        if random.random() < 0.18 and group_pool:
            group_id = group_pool[-1]
            group_size = 2
        elif random.random() < 0.12:
            group_id = f"G_{1000 + i}"
            group_size = random.choice([2, 3])
            group_pool.append(group_id)

        entry_min = arrival_minute()
        entry_t = base + timedelta(minutes=entry_min, seconds=random.randint(0, 59))

        cam_entry = "cam1" if i % 2 == 0 else "CAM1"  # mixed casing on purpose
        events.append({
            "event_type": "entry", "id_token": id_token, "store_code": store_code,
            "camera_id": cam_entry, "event_timestamp": entry_t.isoformat(),
            "is_staff": is_staff, "gender_pred": gender, "age_pred": age,
            "age_bucket": age_bucket, "is_face_hidden": face_hidden,
            "group_id": group_id, "group_size": group_size,
        })

        # dwell: most 2-12 min; a few loiterers >20 min (anomaly signal)
        if random.random() < 0.04:
            dwell_s = random.randint(20 * 60, 40 * 60)
        else:
            dwell_s = random.randint(90, 12 * 60)
        exit_t = entry_t + timedelta(seconds=dwell_s)

        # zone visits during the stay
        visited_revenue = False
        n_zones = random.choices([0, 1, 2, 3], weights=[10, 35, 35, 20])[0]
        cur = entry_t + timedelta(seconds=random.randint(5, 40))
        for _ in range(n_zones):
            z = random.choice(ZONES)
            zid, zname, ztype, rev = z
            zdwell = random.randint(15, 180)
            camn = random.choice(["CAM2", "CAM3", "CAM4", f"PURPLLE_MUM_{store_num}_CAM5"])
            hx, hy = round(random.uniform(50, 700), 1), round(random.uniform(50, 400), 1)
            for et, t in (("zone_entered", cur), ("zone_exited", cur + timedelta(seconds=zdwell))):
                events.append({
                    "event_type": et, "track_id": track_id, "store_id": store_id,
                    "camera_id": camn, "zone_id": zid, "zone_name": zname,
                    "zone_type": ztype, "is_revenue_zone": rev,
                    "event_time": t.isoformat(), "zone_hotspot_x": hx, "zone_hotspot_y": hy,
                    "gender": gender, "age": age, "age_bucket": age_bucket,
                })
            if rev == "Yes":
                visited_revenue = True
            cur += timedelta(seconds=zdwell + random.randint(5, 60))

        # billing queue: most who engaged revenue zones go to bill
        if visited_revenue and random.random() < 0.7:
            join = min(cur, exit_t - timedelta(seconds=10))
            pos_at_join = random.randint(1, 6)
            # billing meltdown window 19:00-19:30 -> long waits + abandonment
            meltdown = 19 * 60 <= (join.hour * 60 + join.minute) <= 19 * 60 + 30
            if meltdown:
                wait = random.randint(140, 320)
                abandoned = random.random() < 0.45
            else:
                wait = random.randint(10, 120)
                abandoned = random.random() < 0.08
            served = None if abandoned else join + timedelta(seconds=wait)
            qexit = join + timedelta(seconds=wait + random.randint(20, 160))
            bz_id, bz_name, bz_type, bz_rev = BILLING_ZONE
            events.append({
                "queue_event_id": f"q_{store_num}_{track_id}",
                "event_type": "queue_abandoned" if abandoned else "queue_completed",
                "track_id": track_id, "store_id": store_id,
                "camera_id": f"PURPLLE_MUM_{store_num}_CAM6",
                "zone_id": bz_id, "zone_name": bz_name, "zone_type": bz_type,
                "is_revenue_zone": bz_rev,
                "queue_join_ts": join.isoformat(),
                "queue_served_ts": served.isoformat() if served else None,
                "queue_exit_ts": qexit.isoformat(),
                "wait_seconds": wait, "queue_position_at_join": pos_at_join,
                "abandoned": abandoned,
                "zone_hotspot_x": round(random.uniform(580, 640), 1),
                "zone_hotspot_y": round(random.uniform(170, 210), 1),
                "gender": gender, "age": age, "age_bucket": age_bucket,
            })

        events.append({
            "event_type": "exit", "id_token": id_token, "store_code": store_code,
            "camera_id": cam_entry, "event_timestamp": exit_t.isoformat(),
            "is_staff": is_staff, "gender_pred": gender, "age_pred": age,
            "age_bucket": age_bucket, "is_face_hidden": face_hidden,
            "group_id": group_id, "group_size": group_size,
        })

    _inject_crowd_burst(events, base, store_id, store_num)
    _inject_after_hours(events, base, store_code, store_num, tok)

    events.sort(key=lambda e: e.get("event_timestamp") or e.get("event_time") or e.get("queue_join_ts"))
    return events


def _inject_crowd_burst(events, base, store_id, store_num):
    """20 people swarm the Fragrance Counter in 90s (promo rush)."""
    z = ZONES[4]  # Fragrance Counter
    t0 = base + timedelta(hours=18, minutes=30)
    for k in range(20):
        trk = 9000 + k
        t = t0 + timedelta(seconds=k * 4)
        for et, tt in (("zone_entered", t), ("zone_exited", t + timedelta(seconds=random.randint(40, 90)))):
            events.append({
                "event_type": et, "track_id": trk, "store_id": store_id,
                "camera_id": "CAM5", "zone_id": z[0], "zone_name": z[1],
                "zone_type": z[2], "is_revenue_zone": z[3], "event_time": tt.isoformat(),
                "zone_hotspot_x": round(random.uniform(300, 360), 1),
                "zone_hotspot_y": round(random.uniform(200, 240), 1),
                "gender": random.choice(_GENDERS), "age": 30, "age_bucket": "25-34",
            })


def _inject_after_hours(events, base, store_code, store_num, tok):
    """3 entries at 02:00-02:10 — store is closed (security anomaly)."""
    for k in range(3):
        tok += 1
        t = base + timedelta(hours=2, minutes=k * 4)
        events.append({
            "event_type": "entry", "id_token": f"ID_{tok}", "store_code": store_code,
            "camera_id": "cam1", "event_timestamp": t.isoformat(),
            "is_staff": False, "gender_pred": "M", "age_pred": 33,
            "age_bucket": "25-34", "is_face_hidden": True,  # masked + after hours
            "group_id": None, "group_size": None,
        })


def iter_raw(**kwargs) -> Iterator[dict]:
    yield from generate_store_day(**kwargs)
