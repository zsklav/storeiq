"""Optional computer-vision frontend.

Turns raw CCTV into the SAME event schema the rest of StoreIQ consumes, so the
analytics/anomaly/API/dashboard stack is identical whether events come from
replay, the synthetic generator, or live video. Heavy deps (ultralytics, torch,
opencv) are imported lazily so importing this package never fails when they're
absent — see docs/CV.md for install + usage.
"""
