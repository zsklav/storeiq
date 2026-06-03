"""Zone geometry: map a tracked person's floor position to a store zone.

Zones are polygons in image (pixel) coordinates, calibrated per camera. A track
point (the bottom-center of its bounding box ~ where the person stands) is
assigned to a zone via point-in-polygon. Transitions between zones across frames
produce zone_entered / zone_exited events.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass
class Zone:
    zone_id: str
    zone_name: str
    zone_type: str          # SHELF | DISPLAY | BILLING | OTHER
    is_revenue_zone: bool
    polygon: list[tuple[float, float]]


def point_in_polygon(x: float, y: float, poly: list[tuple[float, float]]) -> bool:
    """Ray-casting point-in-polygon test."""
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-9) + xi):
            inside = not inside
        j = i
    return inside


class ZoneMap:
    def __init__(self, zones: list[Zone]) -> None:
        self.zones = zones

    @classmethod
    def from_json(cls, path: str | Path) -> "ZoneMap":
        data = json.loads(Path(path).read_text())
        zones = [
            Zone(
                zone_id=z["zone_id"],
                zone_name=z.get("zone_name", z["zone_id"]),
                zone_type=z.get("zone_type", "OTHER"),
                is_revenue_zone=bool(z.get("is_revenue_zone", False)),
                polygon=[tuple(p) for p in z["polygon"]],
            )
            for z in data["zones"]
        ]
        return cls(zones)

    def locate(self, x: float, y: float) -> Optional[Zone]:
        """First zone whose polygon contains the point (zones shouldn't overlap)."""
        for z in self.zones:
            if point_in_polygon(x, y, z.polygon):
                return z
        return None
