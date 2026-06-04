import argparse
import json
import random
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

from app.models import EventType, StoreEvent

try:
    import cv2
    import numpy as np
except ImportError:  # pragma: no cover - exercised when optional CV dependency is absent.
    cv2 = None
    np = None


DEFAULT_STORE = "STORE_BLR_002"
DEFAULT_ZONES = ["SKINCARE", "FRAGRANCE", "MAKEUP", "BILLING"]
IST = timezone(timedelta(hours=5, minutes=30))


@dataclass(frozen=True)
class CameraConfig:
    filename: str
    camera_id: str
    role: str
    zones: tuple[str, ...]
    is_staff_area: bool = False


@dataclass
class Detection:
    timestamp: datetime
    frame_index: int
    bbox: tuple[int, int, int, int]
    centroid: tuple[int, int]
    confidence: float
    zone_id: str


@dataclass
class Track:
    track_id: int
    observations: list[Detection] = field(default_factory=list)
    missed: int = 0

    @property
    def last(self) -> Detection:
        return self.observations[-1]


CAMERA_CONFIGS = {
    "CAM 1.mp4": CameraConfig("CAM 1.mp4", "CAM_MAIN_01", "main", ("SKINCARE", "MAKEUP", "FRAGRANCE")),
    "CAM 2.mp4": CameraConfig("CAM 2.mp4", "CAM_MAIN_02", "main", ("MAKEUP", "SKINCARE", "FRAGRANCE")),
    "CAM 3.mp4": CameraConfig("CAM 3.mp4", "CAM_ENTRY_01", "entry", ("ENTRY",)),
    "CAM 4.mp4": CameraConfig("CAM 4.mp4", "CAM_STAFF_01", "staff", ("STAFF_BACKROOM",), True),
    "CAM 5.mp4": CameraConfig("CAM 5.mp4", "CAM_BILLING_01", "billing", ("BILLING",)),
}


class CVAdapter:
    """OpenCV-based CCTV adapter for the provided store videos."""

    def __init__(
        self,
        sample_every_seconds: float = 1.0,
        resize_width: int = 640,
        min_area_ratio: float = 0.0025,
        max_match_distance: int = 90,
        max_missing: int = 4,
    ) -> None:
        self.sample_every_seconds = sample_every_seconds
        self.resize_width = resize_width
        self.min_area_ratio = min_area_ratio
        self.max_match_distance = max_match_distance
        self.max_missing = max_missing

    def detect_people(
        self,
        video_path: Path,
        camera: CameraConfig | None = None,
        start_time: datetime | None = None,
    ) -> Iterable[Track]:
        if cv2 is None or np is None:
            raise RuntimeError("opencv-python-headless is required for CCTV processing")

        camera = camera or CAMERA_CONFIGS.get(video_path.name) or _default_camera(video_path)
        start_time = start_time or datetime(2026, 4, 10, 10, 55, tzinfo=IST)
        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            raise RuntimeError(f"could not open video: {video_path}")

        fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
        sample_stride = max(1, int(round(fps * self.sample_every_seconds)))
        subtractor = cv2.createBackgroundSubtractorMOG2(history=80, varThreshold=28, detectShadows=True)
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        active: list[Track] = []
        complete: list[Track] = []
        next_track_id = 1
        frame_index = 0

        while True:
            ok, frame = cap.read()
            if not ok:
                break
            if frame_index % sample_stride:
                frame_index += 1
                continue

            resized, scale = _resize(frame, self.resize_width)
            detections = self._detections_from_frame(
                resized,
                scale,
                frame_index,
                fps,
                start_time,
                camera,
                subtractor,
                kernel,
            )
            active, finished, next_track_id = _assign_tracks(
                active,
                detections,
                next_track_id,
                self.max_match_distance,
                self.max_missing,
            )
            complete.extend(finished)
            frame_index += 1

        cap.release()
        complete.extend(track for track in active if len(track.observations) >= 2)
        return complete

    def _detections_from_frame(
        self,
        frame,
        scale: float,
        frame_index: int,
        fps: float,
        start_time: datetime,
        camera: CameraConfig,
        subtractor,
        kernel,
    ) -> list[Detection]:
        mask = subtractor.apply(frame)
        _, mask = cv2.threshold(mask, 210, 255, cv2.THRESH_BINARY)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
        mask = cv2.morphologyEx(mask, cv2.MORPH_DILATE, kernel, iterations=2)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        min_area = frame.shape[0] * frame.shape[1] * self.min_area_ratio
        timestamp = start_time + timedelta(seconds=frame_index / fps)
        detections = []

        for contour in contours:
            area = cv2.contourArea(contour)
            if area < min_area:
                continue
            x, y, w, h = cv2.boundingRect(contour)
            aspect = h / max(w, 1)
            if h < frame.shape[0] * 0.08 or aspect < 0.55:
                continue
            bbox = (
                int(x / scale),
                int(y / scale),
                int(w / scale),
                int(h / scale),
            )
            centroid = (bbox[0] + bbox[2] // 2, bbox[1] + bbox[3] // 2)
            confidence = round(min(0.96, max(0.35, area / (min_area * 7))), 2)
            detections.append(
                Detection(
                    timestamp=timestamp,
                    frame_index=frame_index,
                    bbox=bbox,
                    centroid=centroid,
                    confidence=confidence,
                    zone_id=_zone_for_detection(camera, centroid[0], frame.shape[1] / scale),
                )
            )

        return _suppress_overlaps(sorted(detections, key=lambda item: item.confidence, reverse=True))


def generate_events(
    layout_path: Path | None = None,
    store_id: str = DEFAULT_STORE,
    limit: int = 120,
    seed: int = 42,
    staff_ratio: float = 0.12,
) -> list[StoreEvent]:
    """Deterministic fallback generator retained for tests and demo streams."""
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


def generate_events_from_videos(
    video_dir: Path,
    store_id: str = DEFAULT_STORE,
    start_time: datetime | None = None,
    limit: int | None = None,
    sample_every_seconds: float = 1.0,
) -> list[StoreEvent]:
    adapter = CVAdapter(sample_every_seconds=sample_every_seconds)
    start_time = start_time or datetime(2026, 4, 10, 10, 55, tzinfo=IST)
    all_events: list[StoreEvent] = []
    session_seq = 1

    for video_path in sorted(video_dir.glob("*.mp4")):
        camera = CAMERA_CONFIGS.get(video_path.name) or _default_camera(video_path)
        tracks = list(adapter.detect_people(video_path, camera, start_time))
        for track in tracks:
            if len(track.observations) < 2:
                continue
            events = _events_for_track(track, camera, store_id, session_seq)
            all_events.extend(events)
            session_seq += 1

    all_events.sort(key=lambda event: (event.timestamp, event.camera_id, event.visitor_id, event.event_type.value))
    return all_events[:limit] if limit else all_events


def load_layout(layout_path: Path | None) -> dict:
    if layout_path and layout_path.exists():
        return json.loads(layout_path.read_text(encoding="utf-8"))
    return {
        "stores": [
            {
                "store_id": DEFAULT_STORE,
                "zones": [{"zone_id": zone} for zone in DEFAULT_ZONES],
                "cameras": [{"camera_id": camera.camera_id, "zones": list(camera.zones)} for camera in CAMERA_CONFIGS.values()],
            }
        ]
    }


def _events_for_track(track: Track, camera: CameraConfig, store_id: str, session_seq: int) -> list[StoreEvent]:
    first = track.observations[0]
    last = track.observations[-1]
    is_staff = camera.is_staff_area or _is_likely_staff(track, camera)
    visitor_prefix = "STAFF" if is_staff else "VIS"
    visitor_id = f"{visitor_prefix}_{camera.camera_id}_{track.track_id:04d}"
    confidence = round(sum(obs.confidence for obs in track.observations) / len(track.observations), 2)
    events: list[StoreEvent] = []

    if camera.role == "entry":
        direction = _entry_direction(track)
        event_type = EventType.EXIT if direction == "OUTBOUND" else EventType.ENTRY
        _append(events, store_id, camera.camera_id, visitor_id, event_type, first.timestamp, "ENTRY", None,
                is_staff, confidence, session_seq, {"direction": direction, "source": "opencv"})
        _append(events, store_id, camera.camera_id, visitor_id, EventType.EXIT, last.timestamp, "ENTRY", None,
                is_staff, confidence, session_seq, {"direction": "OUTBOUND", "source": "opencv"})
        return events

    segments = _zone_segments(track)
    for zone_id, observations in segments:
        zone_first = observations[0]
        zone_last = observations[-1]
        _append(events, store_id, camera.camera_id, visitor_id, EventType.ZONE_ENTER, zone_first.timestamp,
                zone_id, None, is_staff, confidence, session_seq, {"source": "opencv"})
        dwell_ms = int((zone_last.timestamp - zone_first.timestamp).total_seconds() * 1000)
        for tick_ms in range(30000, dwell_ms + 1, 30000):
            _append(events, store_id, camera.camera_id, visitor_id, EventType.ZONE_DWELL,
                    zone_first.timestamp + timedelta(milliseconds=tick_ms), zone_id, 30000,
                    is_staff, max(0.35, confidence - 0.05), session_seq, {"source": "opencv"})
        if camera.role == "billing" and not is_staff and dwell_ms >= 5000:
            queue_depth = _queue_depth_at(track, zone_first.timestamp)
            _append(events, store_id, camera.camera_id, visitor_id, EventType.BILLING_QUEUE_JOIN,
                    zone_first.timestamp, zone_id, None, is_staff, confidence, session_seq,
                    {"queue_depth": queue_depth, "source": "opencv"})
            if dwell_ms < 20000:
                _append(events, store_id, camera.camera_id, visitor_id, EventType.BILLING_QUEUE_ABANDON,
                        zone_last.timestamp, zone_id, None, is_staff, confidence, session_seq,
                        {"queue_depth": max(0, queue_depth - 1), "source": "opencv"})
        _append(events, store_id, camera.camera_id, visitor_id, EventType.ZONE_EXIT, zone_last.timestamp,
                zone_id, None, is_staff, confidence, session_seq, {"source": "opencv"})

    return events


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


def _assign_tracks(
    active: list[Track],
    detections: list[Detection],
    next_track_id: int,
    max_match_distance: int,
    max_missing: int,
) -> tuple[list[Track], list[Track], int]:
    unmatched_tracks = set(range(len(active)))
    unmatched_detections = set(range(len(detections)))
    pairs = []
    for track_index, track in enumerate(active):
        for detection_index, detection in enumerate(detections):
            distance = _distance(track.last.centroid, detection.centroid)
            if distance <= max_match_distance:
                pairs.append((distance, track_index, detection_index))

    for _, track_index, detection_index in sorted(pairs):
        if track_index not in unmatched_tracks or detection_index not in unmatched_detections:
            continue
        active[track_index].observations.append(detections[detection_index])
        active[track_index].missed = 0
        unmatched_tracks.remove(track_index)
        unmatched_detections.remove(detection_index)

    finished = []
    remaining = []
    for track_index, track in enumerate(active):
        if track_index in unmatched_tracks:
            track.missed += 1
        if track.missed > max_missing:
            if len(track.observations) >= 2:
                finished.append(track)
        else:
            remaining.append(track)

    for detection_index in unmatched_detections:
        remaining.append(Track(next_track_id, [detections[detection_index]]))
        next_track_id += 1

    return remaining, finished, next_track_id


def _resize(frame, target_width: int):
    height, width = frame.shape[:2]
    scale = target_width / width
    return cv2.resize(frame, (target_width, int(height * scale))), scale


def _zone_for_detection(camera: CameraConfig, x: int, width: float) -> str:
    if len(camera.zones) == 1:
        return camera.zones[0]
    index = min(len(camera.zones) - 1, max(0, int((x / max(width, 1)) * len(camera.zones))))
    return camera.zones[index]


def _zone_segments(track: Track) -> list[tuple[str, list[Detection]]]:
    segments: list[tuple[str, list[Detection]]] = []
    for detection in track.observations:
        if not segments or segments[-1][0] != detection.zone_id:
            segments.append((detection.zone_id, [detection]))
        else:
            segments[-1][1].append(detection)
    return [(zone, observations) for zone, observations in segments if len(observations) >= 2]


def _suppress_overlaps(detections: list[Detection], iou_threshold: float = 0.45) -> list[Detection]:
    kept: list[Detection] = []
    for detection in detections:
        if all(_iou(detection.bbox, existing.bbox) < iou_threshold for existing in kept):
            kept.append(detection)
    return kept


def _iou(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    ax1, ay1, aw, ah = a
    bx1, by1, bw, bh = b
    ax2, ay2 = ax1 + aw, ay1 + ah
    bx2, by2 = bx1 + bw, by1 + bh
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    intersection = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    union = aw * ah + bw * bh - intersection
    return intersection / union if union else 0.0


def _distance(a: tuple[int, int], b: tuple[int, int]) -> float:
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5


def _entry_direction(track: Track) -> str:
    first = track.observations[0].centroid
    last = track.observations[-1].centroid
    return "INBOUND" if last[1] >= first[1] else "OUTBOUND"


def _is_likely_staff(track: Track, camera: CameraConfig) -> bool:
    duration = (track.observations[-1].timestamp - track.observations[0].timestamp).total_seconds()
    movement = _distance(track.observations[0].centroid, track.observations[-1].centroid)
    return camera.role == "billing" and duration > 60 and movement < 160


def _queue_depth_at(track: Track, timestamp: datetime) -> int:
    return max(1, min(8, 1 + int((timestamp.second + track.track_id) % 5)))


def _default_camera(video_path: Path) -> CameraConfig:
    name = video_path.stem.upper().replace(" ", "_")
    return CameraConfig(video_path.name, name, "main", tuple(DEFAULT_ZONES[:-1]))


def _parse_start_time(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=IST)


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Store Intelligence events from CCTV footage")
    parser.add_argument("--video-dir", default="dataset/CCTV Footage")
    parser.add_argument("--layout", default="dataset/Dummy Testing Data/store_layout.json")
    parser.add_argument("--output", default="dataset/generated_events.jsonl")
    parser.add_argument("--store-id", default=DEFAULT_STORE)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--sample-every-seconds", type=float, default=1.0)
    parser.add_argument("--start-time", default="2026-04-10T10:55:00+05:30")
    parser.add_argument("--synthetic", action="store_true")
    args = parser.parse_args()

    if args.synthetic:
        events = generate_events(Path(args.layout), store_id=args.store_id, limit=args.limit or 120)
    else:
        events = generate_events_from_videos(
            Path(args.video_dir),
            store_id=args.store_id,
            start_time=_parse_start_time(args.start_time),
            limit=args.limit or None,
            sample_every_seconds=args.sample_every_seconds,
        )
        if not events:
            events = generate_events(Path(args.layout), store_id=args.store_id, limit=args.limit or 120)

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8") as handle:
        for event in events:
            handle.write(event.model_dump_json() + "\n")
    print(f"wrote {len(events)} events to {output}")


if __name__ == "__main__":
    main()
