# PROMPT:
# Verify that the detection pipeline reads video frames and emits schema-compliant events.
#
# CHANGES MADE:
# Uses a tiny generated MP4 fixture so the test exercises OpenCV without requiring the large CCTV files.

from datetime import datetime, timezone

import pytest

cv2 = pytest.importorskip("cv2")
import numpy as np

from pipeline.detect import generate_events_from_videos


def test_cctv_video_pipeline_emits_events(tmp_path):
    video_path = tmp_path / "CAM 5.mp4"
    writer = cv2.VideoWriter(str(video_path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (320, 180))
    for frame_index in range(45):
        frame = np.zeros((180, 320, 3), dtype=np.uint8)
        x = 30 + frame_index * 3
        cv2.rectangle(frame, (x, 45), (x + 35, 145), (255, 255, 255), -1)
        writer.write(frame)
    writer.release()

    events = generate_events_from_videos(
        tmp_path,
        start_time=datetime(2026, 4, 10, 10, 55, tzinfo=timezone.utc),
        sample_every_seconds=0.2,
    )

    assert events
    assert all(event.camera_id == "CAM_BILLING_01" for event in events)
    assert all(event.zone_id == "BILLING" for event in events)
    assert any(event.event_type.value == "ZONE_ENTER" for event in events)
