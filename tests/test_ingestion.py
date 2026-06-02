# PROMPT:
# Build tests proving event ingestion validates schema, supports partial success, and is idempotent.
#
# CHANGES MADE:
# Assertions were narrowed to the public API contract and deterministic helper events.

from datetime import datetime, timezone


def event(event_id="evt-00000001", visitor_id="VIS_1", event_type="ENTRY", zone_id="ENTRY", is_staff=False):
    return {
        "event_id": event_id,
        "store_id": "STORE_BLR_002",
        "camera_id": "CAM_ENTRY_01",
        "visitor_id": visitor_id,
        "event_type": event_type,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "zone_id": zone_id,
        "dwell_ms": None,
        "is_staff": is_staff,
        "confidence": 0.92,
        "metadata": {"session_seq": 1},
    }


def test_ingest_accepts_valid_batch(client):
    response = client.post("/events/ingest", json={"events": [event()]})
    assert response.status_code == 200
    assert response.json()["accepted"] == 1


def test_ingest_is_idempotent(client):
    payload = {"events": [event()]}
    assert client.post("/events/ingest", json=payload).json()["accepted"] == 1
    second = client.post("/events/ingest", json=payload).json()
    assert second["accepted"] == 0
    assert second["duplicates"] == 1


def test_ingest_reports_partial_success(client):
    invalid = event("evt-00000002")
    invalid["confidence"] = 3
    response = client.post("/events/ingest", json={"events": [event(), invalid]})
    body = response.json()
    assert response.status_code == 200
    assert body["accepted"] == 1
    assert body["rejected"] == 1
    assert body["errors"][0]["event_id"] == "evt-00000002"
