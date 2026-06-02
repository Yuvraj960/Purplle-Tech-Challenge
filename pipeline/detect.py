import argparse
import json
import random
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

from app.models import EventType, StoreEvent

DEFAULT_STORE = "STORE_BLR_002"
DEFAULT_ZONES = ["SKINCARE", "FRAGRANCE", "HAIRCARE", "BILLING"]


class CVAdapter:
    """Future extension point for OpenCV/YOLO detections without changing event contracts."""

    def detect_people(self, video_path: Path) -> Iterable[dict]:
        raise NotImplementedError("Real CCTV model integration is intentionally pluggable.")


def load_layout(layout_path: Path | None) -> dict:
    if layout_path and layout_path.exists():
        return json.loads(layout_path.read_text(encoding="utf-8"))
    return {
        "stores": [
            {
                "store_id": DEFAULT_STORE,
                "zones": [{"zone_id": zone} for zone in DEFAULT_ZONES],
                "cameras": [
                    {"camera_id": "CAM_ENTRY_01", "zones": ["ENTRY"]},
                    {"camera_id": "CAM_MAIN_01", "zones": DEFAULT_ZONES[:-1]},
                    {"camera_id": "CAM_BILLING_01", "zones": ["BILLING"]},
                ],
            }
        ]
    }


def generate_events(
    layout_path: Path | None = None,
    store_id: str = DEFAULT_STORE,
    limit: int = 120,
    seed: int = 42,
    staff_ratio: float = 0.12,
) -> list[StoreEvent]:
    rng = random.Random(seed)
    layout = load_layout(layout_path)
    store = next((s for s in layout.get("stores", []) if s.get("store_id") == store_id), layout["stores"][0])
    zones = [zone["zone_id"] for zone in store.get("zones", []) if zone["zone_id"] != "ENTRY"] or DEFAULT_ZONES
    start = datetime.now(timezone.utc) - timedelta(minutes=16)
    events: list[StoreEvent] = []

    visitor_count = max(4, limit // 8)
    for seq in range(visitor_count):
        is_staff = rng.random() < staff_ratio
        visitor_id = f"VIS_{seq:04d}" if not is_staff else f"STAFF_{seq:03d}"
        session_start = start + timedelta(seconds=seq * 38)
        reentry = seq in {2, 7}
        group_low_confidence = seq in {3, 4}
        base_conf = 0.58 if group_low_confidence else round(rng.uniform(0.82, 0.97), 2)

        _append(events, store_id, "CAM_ENTRY_01", visitor_id, EventType.REENTRY if reentry else EventType.ENTRY,
                session_start, "ENTRY", None, is_staff, base_conf, seq, {"direction": "INBOUND"})

        current = session_start + timedelta(seconds=25)
        visited = rng.sample(zones, k=min(len(zones), rng.randint(2, min(4, len(zones)))))
        if "BILLING" not in visited and rng.random() < 0.65 and not is_staff:
            visited.append("BILLING")
        for zone in visited:
            camera = "CAM_BILLING_01" if zone == "BILLING" else "CAM_MAIN_01"
            _append(events, store_id, camera, visitor_id, EventType.ZONE_ENTER, current, zone, None, is_staff, base_conf, seq)
            dwell = rng.choice([12000, 26000, 31000, 65000, 91000])
            if dwell >= 30000:
                ticks = max(1, dwell // 30000)
                for tick in range(ticks):
                    _append(
                        events,
                        store_id,
                        camera,
                        visitor_id,
                        EventType.ZONE_DWELL,
                        current + timedelta(seconds=30 * (tick + 1)),
                        zone,
                        30000,
                        is_staff,
                        max(0.35, base_conf - (0.07 if tick > 0 else 0)),
                        seq,
                        {"occlusion": group_low_confidence},
                    )
            if zone == "BILLING" and not is_staff:
                queue_depth = rng.randint(1, 7)
                _append(
                    events,
                    store_id,
                    camera,
                    visitor_id,
                    EventType.BILLING_QUEUE_JOIN,
                    current + timedelta(seconds=8),
                    zone,
                    None,
                    is_staff,
                    base_conf,
                    seq,
                    {"queue_depth": queue_depth},
                )
                if rng.random() < 0.22:
                    _append(
                        events,
                        store_id,
                        camera,
                        visitor_id,
                        EventType.BILLING_QUEUE_ABANDON,
                        current + timedelta(seconds=95),
                        zone,
                        None,
                        is_staff,
                        base_conf,
                        seq,
                        {"queue_depth": max(0, queue_depth - 1)},
                    )
            current += timedelta(milliseconds=dwell + 14000)
            _append(events, store_id, camera, visitor_id, EventType.ZONE_EXIT, current, zone, None, is_staff, base_conf, seq)

        _append(events, store_id, "CAM_ENTRY_01", visitor_id, EventType.EXIT, current + timedelta(seconds=20),
                "ENTRY", None, is_staff, base_conf, seq, {"direction": "OUTBOUND"})
        if len(events) >= limit:
            break

    return sorted(events, key=lambda event: event.timestamp)[:limit]


def _append(
    events: list[StoreEvent],
    store_id: str,
    camera_id: str,
    visitor_id: str,
    event_type: EventType,
    timestamp: datetime,
    zone_id: str | None,
    dwell_ms: int | None,
    is_staff: bool,
    confidence: float,
    session_seq: int,
    metadata: dict | None = None,
) -> None:
    meta = {"session_seq": session_seq}
    meta.update(metadata or {})
    events.append(
        StoreEvent(
            event_id=str(uuid.uuid4()),
            store_id=store_id,
            camera_id=camera_id,
            visitor_id=visitor_id,
            event_type=event_type,
            timestamp=timestamp,
            zone_id=zone_id,
            dwell_ms=dwell_ms,
            is_staff=is_staff,
            confidence=confidence,
            metadata=meta,
        )
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Store Intelligence events")
    parser.add_argument("--layout", default="data/store_layout.json")
    parser.add_argument("--output", default="data/sample_events.jsonl")
    parser.add_argument("--limit", type=int, default=120)
    args = parser.parse_args()
    events = generate_events(Path(args.layout), limit=args.limit)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8") as handle:
        for event in events:
            handle.write(event.model_dump_json() + "\n")
    print(f"wrote {len(events)} events to {output}")


if __name__ == "__main__":
    main()
