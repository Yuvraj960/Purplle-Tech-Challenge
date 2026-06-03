from collections import defaultdict
from datetime import datetime, timedelta, timezone
from statistics import mean

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db_models import EventRecord, TransactionRecord

BILLING_ZONE = "BILLING"


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _events(db: Session, store_id: str) -> list[EventRecord]:
    return list(
        db.scalars(
            select(EventRecord)
            .where(EventRecord.store_id == store_id)
            .order_by(EventRecord.timestamp.asc(), EventRecord.id.asc())
        )
    )


def _customer_events(db: Session, store_id: str) -> list[EventRecord]:
    return [event for event in _events(db, store_id) if not event.is_staff]


def _transactions(db: Session, store_id: str) -> list[TransactionRecord]:
    return list(
        db.scalars(
            select(TransactionRecord)
            .where(TransactionRecord.store_id == store_id)
            .order_by(TransactionRecord.timestamp.asc())
        )
    )


def attributed_purchasers(db: Session, store_id: str) -> set[str]:
    events = _customer_events(db, store_id)
    billing_events = [
        event
        for event in events
        if event.event_type in {"BILLING_QUEUE_JOIN", "ZONE_ENTER", "ZONE_DWELL"} and event.zone_id == BILLING_ZONE
    ]
    purchasers: set[str] = set()
    for txn in _transactions(db, store_id):
        txn_ts = _utc(txn.timestamp)
        window_start = txn_ts - timedelta(minutes=5)
        candidates = [
            event
            for event in billing_events
            if window_start <= _utc(event.timestamp) <= txn_ts and event.visitor_id not in purchasers
        ]
        if candidates:
            purchasers.add(candidates[-1].visitor_id)
    return purchasers


def current_queue_depth(db: Session, store_id: str) -> int:
    joins: dict[str, EventRecord] = {}
    for event in _customer_events(db, store_id):
        if event.zone_id != BILLING_ZONE:
            continue
        if event.event_type == "BILLING_QUEUE_JOIN":
            joins[event.visitor_id] = event
        elif event.event_type in {"ZONE_EXIT", "EXIT", "BILLING_QUEUE_ABANDON"}:
            joins.pop(event.visitor_id, None)
    return len(joins)


def metrics(db: Session, store_id: str) -> dict:
    events = _customer_events(db, store_id)
    unique_visitors = {event.visitor_id for event in events if event.event_type in {"ENTRY", "REENTRY"}}
    purchasers = attributed_purchasers(db, store_id)
    dwell_by_zone: dict[str, list[int]] = defaultdict(list)
    abandon_count = 0
    queue_joins = set()
    for event in events:
        if event.event_type == "ZONE_DWELL" and event.zone_id and event.dwell_ms is not None:
            dwell_by_zone[event.zone_id].append(event.dwell_ms)
        if event.event_type == "BILLING_QUEUE_JOIN":
            queue_joins.add(event.visitor_id)
        if event.event_type == "BILLING_QUEUE_ABANDON":
            abandon_count += 1
    conversion_rate = round(len(purchasers) / len(unique_visitors), 4) if unique_visitors else 0.0
    abandonment_rate = round(abandon_count / len(queue_joins), 4) if queue_joins else 0.0
    return {
        "store_id": store_id,
        "unique_visitors": len(unique_visitors),
        "purchases": len(purchasers),
        "conversion_rate": conversion_rate,
        "average_dwell_per_zone": {
            zone: round(mean(values) / 1000, 2) for zone, values in sorted(dwell_by_zone.items())
        },
        "queue_depth": current_queue_depth(db, store_id),
        "abandonment_rate": abandonment_rate,
    }


def funnel(db: Session, store_id: str) -> dict:
    events = _customer_events(db, store_id)
    entered = {event.visitor_id for event in events if event.event_type in {"ENTRY", "REENTRY"}}
    zone_visit = {event.visitor_id for event in events if event.event_type in {"ZONE_ENTER", "ZONE_DWELL"}}
    queued = {event.visitor_id for event in events if event.event_type == "BILLING_QUEUE_JOIN"}
    purchased = attributed_purchasers(db, store_id)
    stages = [
        ("Entry", entered),
        ("Zone Visit", zone_visit),
        ("Billing Queue", queued),
        ("Purchase", purchased),
    ]
    total = len(entered)
    response = []
    previous_count = total
    for name, visitors in stages:
        count = len(visitors)
        response.append(
            {
                "stage": name,
                "count": count,
                "conversion_from_entry": round(count / total, 4) if total else 0.0,
                "dropoff_from_previous": round((previous_count - count) / previous_count, 4)
                if previous_count
                else 0.0,
            }
        )
        previous_count = count
    return {"store_id": store_id, "stages": response}


def heatmap(db: Session, store_id: str) -> dict:
    events = _customer_events(db, store_id)
    visitors = {event.visitor_id for event in events if event.event_type in {"ENTRY", "REENTRY"}}
    visits: dict[str, set[str]] = defaultdict(set)
    dwells: dict[str, list[int]] = defaultdict(list)
    for event in events:
        if event.event_type == "ZONE_ENTER" and event.zone_id:
            visits[event.zone_id].add(event.visitor_id)
        if event.event_type == "ZONE_DWELL" and event.zone_id and event.dwell_ms is not None:
            dwells[event.zone_id].append(event.dwell_ms)
    max_visit_count = max((len(v) for v in visits.values()), default=0)
    zones = sorted(set(visits) | set(dwells))
    return {
        "store_id": store_id,
        "data_confidence": "LOW" if len(visitors) < 20 else "HIGH",
        "zones": [
            {
                "zone_id": zone,
                "visit_frequency": len(visits[zone]),
                "average_dwell_seconds": round(mean(dwells[zone]) / 1000, 2) if dwells[zone] else 0.0,
                "normalized_score": round((len(visits[zone]) / max_visit_count) * 100, 2)
                if max_visit_count
                else 0.0,
            }
            for zone in zones
        ],
    }


def anomalies(db: Session, store_id: str, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    items = []
    m = metrics(db, store_id)
    if m["queue_depth"] >= 5:
        items.append(
            {
                "type": "QUEUE_SPIKE",
                "severity": "CRITICAL" if m["queue_depth"] >= 8 else "WARN",
                "suggested_action": "Open another billing counter or dispatch staff to billing.",
            }
        )

    current_conversion = m["conversion_rate"]
    baseline = _baseline_conversion(db, store_id, now)
    if baseline is not None and baseline > 0 and current_conversion < baseline * 0.65:
        items.append(
            {
                "type": "CONVERSION_DROP",
                "severity": "WARN",
                "suggested_action": "Inspect funnel drop-offs and billing availability for the current shift.",
            }
        )

    recent_cutoff = now - timedelta(minutes=30)
    zone_activity: dict[str, datetime] = {}
    for event in _customer_events(db, store_id):
        if event.zone_id and event.event_type in {"ZONE_ENTER", "ZONE_DWELL"}:
            event_ts = _utc(event.timestamp)
            zone_activity[event.zone_id] = max(zone_activity.get(event.zone_id, event_ts), event_ts)
    for zone, last_seen in sorted(zone_activity.items()):
        if _utc(last_seen) < recent_cutoff:
            items.append(
                {
                    "type": "DEAD_ZONE",
                    "zone_id": zone,
                    "severity": "INFO",
                    "suggested_action": "Check merchandising, signage, and camera coverage for this zone.",
                }
            )
    return {"store_id": store_id, "anomalies": items}


def _baseline_conversion(db: Session, store_id: str, now: datetime) -> float | None:
    start = now - timedelta(days=7)
    historic_events = [
        event
        for event in _customer_events(db, store_id)
        if start <= _utc(event.timestamp) < now - timedelta(hours=1)
    ]
    if not historic_events:
        return None
    visitors = {event.visitor_id for event in historic_events if event.event_type in {"ENTRY", "REENTRY"}}
    txns = [
        txn
        for txn in _transactions(db, store_id)
        if start <= _utc(txn.timestamp) < now - timedelta(hours=1)
    ]
    if not visitors:
        return None
    return len(txns) / len(visitors)


def health(db: Session) -> dict:
    rows = list(db.scalars(select(EventRecord).order_by(EventRecord.timestamp.asc())))
    now = datetime.now(timezone.utc)
    last_by_store: dict[str, datetime] = {}
    for row in rows:
        last_by_store[row.store_id] = _utc(row.timestamp)
    stores = {}
    for store_id, timestamp in last_by_store.items():
        lag_seconds = (now - timestamp).total_seconds()
        stores[store_id] = {
            "last_event_timestamp": timestamp.isoformat(),
            "lag_seconds": round(lag_seconds, 2),
            "status": "STALE_FEED" if lag_seconds > 600 else "OK",
        }
    return {"status": "OK", "stores": stores}
