"""POS transaction schema.

Source columns (data/samples/pos_transactions.csv):
  order_id, order_date(DD-MM-YYYY), order_time(HH:MM:SS), store_id, product_id,
  brand_name, total_amount

Real-world quirks handled:
  - `total_amount` is sometimes 0 / 0.8 / 1  -> free gifts, samples, or
    rounding. We keep them (they ARE footfall-converting events) but flag
    `is_zero_value` so revenue math can exclude them when needed.
  - date + time are two columns -> merged into one `ordered_at` timestamp.
  - several line-items share one `order_time` -> they belong to one basket;
    `order_key` groups them so "transactions" != "line items".
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, computed_field


class PosTransaction(BaseModel):
    order_id: int
    ordered_at: datetime
    store_id: str            # normalized to "ST####" to match event store_id
    product_id: int
    brand_name: Optional[str] = None
    total_amount: float = 0.0

    @computed_field  # type: ignore[prop-decorator]
    @property
    def is_zero_value(self) -> bool:
        return self.total_amount <= 1.0

    @computed_field  # type: ignore[prop-decorator]
    @property
    def order_key(self) -> str:
        """Group line-items into a single basket (same store+timestamp)."""
        return f"{self.store_id}@{self.ordered_at.isoformat()}"
