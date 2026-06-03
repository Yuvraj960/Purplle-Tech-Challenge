import json

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db_models import EventRecord, TransactionRecord
from app.models import IngestRequest, IngestResponse, RejectedEvent, StoreEvent, TransactionIn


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
