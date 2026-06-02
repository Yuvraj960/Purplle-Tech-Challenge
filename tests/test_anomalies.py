# PROMPT:
# Verify queue, dead-zone, stale-feed, funnel, heatmap, and health behavior from generated events.
#
# CHANGES MADE:
# Used direct endpoint assertions and minimal event payloads for deterministic coverage.

from datetime import datetime, timedelta, timezone


def event(event_id, visitor, event_type, ts, zone="ENTRY", queue_depth=None):
    metadata = {"session_seq": 1}
    if queue_depth is not None:
        metadata["queue_depth"] = queue_depth
    return {
        "event_id": event_id,
        "store_id": "STORE_BLR_002",
        "camera_id": "CAM_BILLING_01" if zone == "BILLING" else "CAM_MAIN_01",
        "visitor_id": visitor,
        "event_type": event_type,
        "timestamp": ts.isoformat(),
        "zone_id": zone,
        "dwell_ms": 30000 if event_type == "ZONE_DWELL" else None,
        "is_staff": False,
        "confidence": 0.88,
        "metadata": metadata,
    }


def test_queue_spike_anomaly(client):
    now = datetime.now(timezone.utc)
    events = []
    for index in range(5):
        visitor = f"VIS_{index}"
        events.append(event(f"entry-{index}", visitor, "ENTRY", now))
        events.append(event(f"queue-{index}", visitor, "BILLING_QUEUE_JOIN", now, zone="BILLING", queue_depth=index + 1))
    client.post("/events/ingest", json={"events": events})
    body = client.get("/stores/STORE_BLR_002/anomalies").json()
    assert any(item["type"] == "QUEUE_SPIKE" for item in body["anomalies"])


def test_dead_zone_and_stale_feed(client):
    old = datetime.now(timezone.utc) - timedelta(minutes=45)
    client.post(
        "/events/ingest",
        json={"events": [event("entry-old", "VIS_1", "ENTRY", old), event("zone-old", "VIS_1", "ZONE_ENTER", old, zone="SKINCARE")]},
    )
    anomalies = client.get("/stores/STORE_BLR_002/anomalies").json()["anomalies"]
    assert any(item["type"] == "DEAD_ZONE" for item in anomalies)
    health = client.get("/health").json()
    assert health["stores"]["STORE_BLR_002"]["status"] == "STALE_FEED"


def test_funnel_and_heatmap(client):
    now = datetime.now(timezone.utc)
    client.post(
        "/events/ingest",
        json={
            "events": [
                event("entry-1", "VIS_1", "ENTRY", now),
                event("zone-1", "VIS_1", "ZONE_ENTER", now, zone="SKINCARE"),
                event("dwell-1", "VIS_1", "ZONE_DWELL", now, zone="SKINCARE"),
                event("queue-1", "VIS_1", "BILLING_QUEUE_JOIN", now, zone="BILLING"),
            ]
        },
    )
    assert client.get("/stores/STORE_BLR_002/funnel").json()["stages"][0]["count"] == 1
    heatmap = client.get("/stores/STORE_BLR_002/heatmap").json()
    assert heatmap["data_confidence"] == "LOW"
    assert heatmap["zones"][0]["visit_frequency"] == 1
