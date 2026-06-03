"""Video -> events: YOLOv8 person detection + ByteTrack, emitted in feed schema.

Pipeline per frame:
  1. YOLOv8 detects persons (class 0); ByteTrack assigns stable track_ids.
  2. Each track's floor point (bbox bottom-center) -> ZoneMap -> current zone.
  3. State machine per track turns positions into events:
       - first sighting               -> `entry`
       - crosses into / out of a zone -> `zone_entered` / `zone_exited`
       - disappears for >gap frames    -> `exit`
  4. Events are emitted as raw dicts (same shape as the provided sample) via a
     callback — write to JSONL, or POST to the API's /api/ingest gateway.

Honesty note: a person detector gives position + track, NOT gender/age. Those
fields are emitted as unknown here; a soft-biometric model (e.g. FairFace) would
slot in at step 2 to populate them. The pipeline already handles unknowns
gracefully (gender="U", age=None), so nothing downstream breaks.

Heavy imports (ultralytics, cv2) are done inside run() so this file imports fine
without them. See docs/CV.md.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable, Optional

from .zones import Zone, ZoneMap

EmitFn = Callable[[dict], None]


@dataclass
class _TrackState:
    last_seen_frame: int
    current_zone: Optional[str] = None
    entered: bool = False
    zone_enter_dt: Optional[datetime] = None


@dataclass
class VideoEventExtractor:
    store_num: int = 1099
    camera_id: str = "CAM1"
    model_name: str = "yolov8n.pt"     # nano: CPU-friendly
    conf: float = 0.35
    frame_stride: int = 3              # process every Nth frame (CPU budget)
    disappear_gap_frames: int = 30     # frames absent before declaring exit
    start_dt: Optional[datetime] = None
    zones: Optional[ZoneMap] = None
    _tracks: dict[int, _TrackState] = field(default_factory=dict, init=False)

    def _ts(self, frame_idx: int, fps: float) -> str:
        base = self.start_dt or datetime(2026, 3, 10, 18, 0, 0)
        return (base + timedelta(seconds=frame_idx / (fps or 25.0))).isoformat()

    def run(self, video_path: str, emit: EmitFn) -> dict:
        """Process a video, calling emit(raw_event_dict) for each event."""
        from ultralytics import YOLO  # lazy

        model = YOLO(self.model_name)
        store_id = f"ST{self.store_num}"
        store_code = f"store_{self.store_num}"
        counts = {"entry": 0, "exit": 0, "zone_entered": 0, "zone_exited": 0}
        fps = 25.0
        last_frame = 0

        results = model.track(
            source=video_path, classes=[0], conf=self.conf,
            tracker="bytetrack.yaml", stream=True, verbose=False,
        )
        for frame_idx, res in enumerate(results):
            if res.orig_shape:  # capture real fps if available
                fps = getattr(getattr(res, "speed", None), "fps", fps) or fps
            if frame_idx % self.frame_stride != 0:
                continue
            last_frame = frame_idx
            ts = self._ts(frame_idx, fps)
            seen_ids: set[int] = set()

            boxes = getattr(res, "boxes", None)
            if boxes is not None and boxes.id is not None:
                for box, tid in zip(boxes.xyxy.tolist(), boxes.id.tolist()):
                    tid = int(tid)
                    seen_ids.add(tid)
                    x1, y1, x2, y2 = box
                    fx, fy = (x1 + x2) / 2.0, y2          # floor point
                    st = self._tracks.get(tid)
                    if st is None:
                        st = _TrackState(last_seen_frame=frame_idx)
                        self._tracks[tid] = st
                        emit(self._footfall("entry", tid, store_code, ts))
                        counts["entry"] += 1
                        st.entered = True
                    st.last_seen_frame = frame_idx

                    zone = self.zones.locate(fx, fy) if self.zones else None
                    new_zone_id = zone.zone_id if zone else None
                    if new_zone_id != st.current_zone:
                        if st.current_zone is not None:
                            emit(self._zone("zone_exited", tid, store_id, ts,
                                            self._zone_obj(st.current_zone), fx, fy))
                            counts["zone_exited"] += 1
                        if zone is not None:
                            emit(self._zone("zone_entered", tid, store_id, ts, zone, fx, fy))
                            counts["zone_entered"] += 1
                        st.current_zone = new_zone_id

            # exits: tracks unseen for too long
            for tid, st in list(self._tracks.items()):
                if tid in seen_ids:
                    continue
                if frame_idx - st.last_seen_frame > self.disappear_gap_frames:
                    emit(self._footfall("exit", tid, store_code, self._ts(frame_idx, fps)))
                    counts["exit"] += 1
                    del self._tracks[tid]

        # flush remaining as exits at end of video
        end_ts = self._ts(last_frame, fps)
        for tid in list(self._tracks):
            emit(self._footfall("exit", tid, store_code, end_ts))
            counts["exit"] += 1
            del self._tracks[tid]

        return counts

    # -- raw-event builders (feed schema) ---------------------------------
    def _footfall(self, etype: str, tid: int, store_code: str, ts: str) -> dict:
        return {
            "event_type": etype, "id_token": f"CVID_{tid}", "store_code": store_code,
            "camera_id": self.camera_id, "event_timestamp": ts,
            "is_staff": False, "gender_pred": None, "age_pred": None,
            "age_bucket": None, "is_face_hidden": None, "group_id": None, "group_size": None,
        }

    def _zone(self, etype: str, tid: int, store_id: str, ts: str,
              zone: Zone, fx: float, fy: float) -> dict:
        return {
            "event_type": etype, "track_id": tid, "store_id": store_id,
            "camera_id": self.camera_id, "zone_id": zone.zone_id,
            "zone_name": zone.zone_name, "zone_type": zone.zone_type,
            "is_revenue_zone": "Yes" if zone.is_revenue_zone else "No",
            "event_time": ts, "zone_hotspot_x": round(fx, 1), "zone_hotspot_y": round(fy, 1),
            "gender": None, "age": None, "age_bucket": None,
        }

    def _zone_obj(self, zone_id: str) -> Zone:
        for z in (self.zones.zones if self.zones else []):
            if z.zone_id == zone_id:
                return z
        return Zone(zone_id, zone_id, "OTHER", False, [])
