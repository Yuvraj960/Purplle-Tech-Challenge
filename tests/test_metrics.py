# PROMPT:
# Test customer analytics edge cases: empty store, all staff, zero purchases, re-entry, and POS attribution.
#
# CHANGES MADE:
# Added compact event factories so each case states only the behavior under test.

from datetime import datetime, timedelta, timezone


def e(event_id, visitor, event_type, ts, zone="ENTRY", staff=False, dwell=None):
    camera = "CAM_BILLING_01" if zone == "BILLING" else "CAM_ENTRY_01"
    return {
        "event_id": event_id,
        "store_id": "STORE_BLR_002",
        "camera_id": camera,
        "visitor_id": visitor,
        "event_type": event_type,
        "timestamp": ts.isoformat(),
        "zone_id": zone,
        "dwell_ms": dwell,
        "is_staff": staff,
        "confidence": 0.9,
        "metadata": {"session_seq": 1},
    }


def ingest(client, events):
    response = client.post("/events/ingest", json={"events": events})
    assert response.status_code == 200
    return response


def test_empty_store_metrics_are_valid(client):
    body = client.get("/stores/STORE_EMPTY/metrics").json()
    assert body["unique_visitors"] == 0
    assert body["conversion_rate"] == 0.0
    assert body["queue_depth"] == 0


def test_all_staff_are_excluded(client):
    now = datetime.now(timezone.utc)
    ingest(client, [e("staff-1", "STAFF_1", "ENTRY", now, staff=True)])
    assert client.get("/stores/STORE_BLR_002/metrics").json()["unique_visitors"] == 0


def test_zero_purchase_store_has_zero_conversion(client):
    now = datetime.now(timezone.utc)
    ingest(client, [e("cust-1", "VIS_1", "ENTRY", now)])
    body = client.get("/stores/STORE_BLR_002/metrics").json()
    assert body["unique_visitors"] == 1
    assert body["conversion_rate"] == 0.0


def test_reentry_does_not_inflate_unique_visitor_count(client):
    now = datetime.now(timezone.utc)
    ingest(client, [e("cust-1", "VIS_1", "ENTRY", now), e("cust-2", "VIS_1", "REENTRY", now + timedelta(minutes=3))])
    assert client.get("/stores/STORE_BLR_002/metrics").json()["unique_visitors"] == 1


def test_billing_attribution_within_five_minutes(client):
    now = datetime.now(timezone.utc)
    ingest(client, [e("cust-1", "VIS_1", "ENTRY", now), e("bill-1", "VIS_1", "BILLING_QUEUE_JOIN", now, zone="BILLING")])
    from app.database import session_scope
    from app.ingestion import upsert_transaction
    from app.models import TransactionIn

    with session_scope() as db:
        upsert_transaction(
            db,
            TransactionIn(
                store_id="STORE_BLR_002",
                transaction_id="TXN_TEST_1",
                timestamp=now + timedelta(minutes=4),
                basket_value_inr=1000,
            ),
        )
    body = client.get("/stores/STORE_BLR_002/metrics").json()
    assert body["purchases"] == 1
    assert body["conversion_rate"] == 1.0


def test_billing_only_track_counts_as_inferred_visitor(client):
    now = datetime.now(timezone.utc)
    ingest(client, [e("bill-1", "VIS_BILLING_1", "BILLING_QUEUE_JOIN", now, zone="BILLING")])
    from app.database import session_scope
    from app.ingestion import upsert_transaction
    from app.models import TransactionIn

    with session_scope() as db:
        upsert_transaction(
            db,
            TransactionIn(
                store_id="STORE_BLR_002",
                transaction_id="TXN_TEST_2",
                timestamp=now + timedelta(minutes=2),
                basket_value_inr=500,
            ),
        )
    body = client.get("/stores/STORE_BLR_002/metrics").json()
    assert body["unique_visitors"] == 1
    assert body["purchases"] == 1
    assert body["conversion_rate"] == 1.0
