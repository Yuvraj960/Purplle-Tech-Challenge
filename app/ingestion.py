import json
from collections import defaultdict
from csv import DictReader
from datetime import timedelta, timezone
from pathlib import Path

from dateutil import parser as date_parser
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db_models import EventRecord, TransactionRecord
from app.models import IngestRequest, IngestResponse, RejectedEvent, StoreEvent, TransactionIn

IST = timezone(timedelta(hours=5, minutes=30))


def _to_record(event: StoreEvent) -> EventRecord:
    return EventRecord(
        event_id=event.event_id,
        store_id=event.store_id,
        camera_id=event.camera_id,
        visitor_id=event.visitor_id,
        event_type=event.event_type.value,
        timestamp=event.timestamp,
        zone_id=event.zone_id,
        dwell_ms=event.dwell_ms,
        is_staff=event.is_staff,
        confidence=event.confidence,
        metadata_json=json.dumps(event.metadata),
    )


def ingest_events(db: Session, request: IngestRequest) -> IngestResponse:
    accepted = 0
    duplicates = 0
    errors: list[RejectedEvent] = []

    for index, raw_event in enumerate(request.events):
        event_id = raw_event.get("event_id") if isinstance(raw_event, dict) else None
        try:
            event = StoreEvent.model_validate(raw_event)
        except ValidationError as exc:
            errors.append(
                RejectedEvent(
                    index=index,
                    event_id=event_id,
                    errors=[f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()],
                )
            )
            continue

        exists = db.scalar(select(EventRecord.id).where(EventRecord.event_id == event.event_id))
        if exists is not None:
            duplicates += 1
            continue

        db.add(_to_record(event))
        try:
            db.flush()
            accepted += 1
        except IntegrityError:
            db.rollback()
            duplicates += 1

    db.commit()
    return IngestResponse(accepted=accepted, duplicates=duplicates, rejected=len(errors), errors=errors)


def upsert_transaction(db: Session, transaction: TransactionIn) -> bool:
    exists = db.scalar(
        select(TransactionRecord.id).where(TransactionRecord.transaction_id == transaction.transaction_id)
    )
    if exists is not None:
        return False
    db.add(
        TransactionRecord(
            store_id=transaction.store_id,
            transaction_id=transaction.transaction_id,
            timestamp=transaction.timestamp,
            basket_value_inr=transaction.basket_value_inr,
        )
    )
    db.commit()
    return True


def import_transactions_csv(db: Session, csv_path: Path, store_id_override: str | None = None) -> dict:
    """Import dummy-schema or Purplle line-item POS CSVs as order-level transactions."""
    with csv_path.open(newline="", encoding="utf-8-sig") as handle:
        rows = list(DictReader(handle))

    if not rows:
        return {"accepted": 0, "duplicates": 0, "source_rows": 0}

    transactions = (
        _parse_dummy_transactions(rows, store_id_override)
        if {"transaction_id", "timestamp", "basket_value_inr"}.issubset(rows[0])
        else _parse_purplle_transactions(rows, store_id_override)
    )

    accepted = 0
    duplicates = 0
    for transaction in transactions:
        if upsert_transaction(db, transaction):
            accepted += 1
        else:
            duplicates += 1
    return {"accepted": accepted, "duplicates": duplicates, "source_rows": len(rows)}


def _parse_dummy_transactions(rows: list[dict], store_id_override: str | None) -> list[TransactionIn]:
    transactions = []
    for row in rows:
        transactions.append(
            TransactionIn(
                store_id=store_id_override or row["store_id"],
                transaction_id=row["transaction_id"],
                timestamp=_parse_timestamp(row["timestamp"], timezone.utc),
                basket_value_inr=float(row["basket_value_inr"] or 0),
            )
        )
    return transactions


def _parse_purplle_transactions(rows: list[dict], store_id_override: str | None) -> list[TransactionIn]:
    grouped: dict[str, dict] = {}
    totals: dict[str, float] = defaultdict(float)
    for row in rows:
        transaction_id = row.get("order_id") or row.get("invoice_number")
        if not transaction_id:
            continue
        grouped.setdefault(transaction_id, row)
        totals[transaction_id] += _money(row.get("total_amount") or row.get("NMV") or row.get("GMV"))

    transactions = []
    for transaction_id, row in grouped.items():
        transactions.append(
            TransactionIn(
                store_id=store_id_override or row.get("store_id") or row.get("store_name") or "UNKNOWN_STORE",
                transaction_id=str(transaction_id),
                timestamp=_parse_timestamp(f"{row.get('order_date', '')} {row.get('order_time', '')}".strip(), IST),
                basket_value_inr=round(totals[transaction_id], 2),
            )
        )
    return sorted(transactions, key=lambda item: item.timestamp)


def _parse_timestamp(value: str, default_tz):
    timestamp = date_parser.parse(value, dayfirst=True)
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=default_tz)
    return timestamp


def _money(value: str | None) -> float:
    try:
        return float(value or 0)
    except ValueError:
        return 0.0
