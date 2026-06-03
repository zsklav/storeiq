"""Central configuration.

Everything tunable lives here so the same code runs in three modes:
  - demo    : in-memory event bus + DuckDB file, replay the sample JSONL
  - redis   : Redis Streams transport (production-shaped)
  - cv       : generate events from raw video, then run the same pipeline

Values come from environment variables (12-factor) with sensible defaults so a
fresh clone runs with zero setup.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
SAMPLES_DIR = DATA_DIR / "samples"


def _env_bool(key: str, default: bool) -> bool:
    return os.getenv(key, str(default)).strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Settings:
    # --- transport ---------------------------------------------------------
    # "memory" = in-process broker (zero setup). "redis" = Redis Streams.
    bus_backend: str = os.getenv("STOREIQ_BUS", "memory")
    redis_url: str = os.getenv("STOREIQ_REDIS_URL", "redis://localhost:6379/0")
    stream_key: str = os.getenv("STOREIQ_STREAM", "storeiq.events")
    consumer_group: str = os.getenv("STOREIQ_GROUP", "analytics")

    # --- storage -----------------------------------------------------------
    duckdb_path: str = os.getenv("STOREIQ_DB", str(DATA_DIR / "storeiq.duckdb"))

    # --- data sources ------------------------------------------------------
    events_path: str = os.getenv("STOREIQ_EVENTS", str(SAMPLES_DIR / "sample_events.jsonl"))
    pos_path: str = os.getenv("STOREIQ_POS", str(SAMPLES_DIR / "pos_transactions.csv"))

    # --- replay ------------------------------------------------------------
    # >1 speeds up wall-clock replay (e.g. 60 = 1 real min per simulated min).
    replay_speed: float = float(os.getenv("STOREIQ_REPLAY_SPEED", "60"))
    # If true, ignore inter-event gaps and emit as fast as possible.
    replay_burst: bool = _env_bool("STOREIQ_REPLAY_BURST", False)

    # --- analytics windows -------------------------------------------------
    rollup_seconds: int = int(os.getenv("STOREIQ_ROLLUP_SEC", "60"))

    # --- anomaly thresholds (operational, tunable per store) ---------------
    crowd_zone_occupancy: int = int(os.getenv("STOREIQ_CROWD_OCC", "5"))
    # 15 min: long enough to clear normal browsing (avg dwell ~7 min) and flag
    # only genuine lingering — avoids alarm fatigue.
    loiter_dwell_seconds: int = int(os.getenv("STOREIQ_LOITER_SEC", "900"))
    queue_wait_warn_seconds: int = int(os.getenv("STOREIQ_QUEUE_WARN", "120"))
    queue_abandon_rate_warn: float = float(os.getenv("STOREIQ_ABANDON_WARN", "0.30"))
    store_open_hour: int = int(os.getenv("STOREIQ_OPEN_HOUR", "9"))
    store_close_hour: int = int(os.getenv("STOREIQ_CLOSE_HOUR", "22"))

    # --- api ---------------------------------------------------------------
    api_host: str = os.getenv("STOREIQ_API_HOST", "0.0.0.0")
    api_port: int = int(os.getenv("STOREIQ_API_PORT", "8000"))


settings = Settings()
