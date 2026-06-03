"""Load POS transactions, normalized to line up with event store IDs."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Iterator

import pandas as pd

from ..schemas.pos import PosTransaction
from .normalizer import normalize_store_id


def load_pos(path: str | Path) -> list[PosTransaction]:
    """Read the POS CSV into validated PosTransaction rows.

    Tolerant of the real-world quirks in the sample:
      - DD-MM-YYYY dates + separate time column -> merged timestamp
      - store_id normalized to ST#### (matches the event feed)
      - bad rows are skipped individually, not fatal for the whole file
    """
    path = Path(path)
    if not path.exists():
        return []

    df = pd.read_csv(path, dtype=str).fillna("")
    rows: list[PosTransaction] = []
    for _, r in df.iterrows():
        try:
            ordered_at = datetime.strptime(
                f"{r['order_date']} {r['order_time']}", "%d-%m-%Y %H:%M:%S"
            )
            store_id, _ = normalize_store_id(r["store_id"])
            rows.append(
                PosTransaction(
                    order_id=int(r["order_id"]),
                    ordered_at=ordered_at,
                    store_id=store_id,
                    product_id=int(float(r["product_id"])),
                    brand_name=(r.get("brand_name") or None),
                    total_amount=float(r["total_amount"] or 0.0),
                )
            )
        except (ValueError, KeyError, TypeError):
            # one malformed line shouldn't sink the load
            continue
    return rows


def iter_pos(path: str | Path) -> Iterator[PosTransaction]:
    yield from load_pos(path)
