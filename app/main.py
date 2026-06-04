import asyncio
import os
from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.analytics import anomalies, funnel, health, heatmap, metrics
from app.database import get_db, init_db, session_scope
from app.errors import db_exception_handler, http_exception_handler, unhandled_exception_handler
from app.ingestion import import_transactions_csv, ingest_events, upsert_transaction
from app.logging_config import StructuredLoggingMiddleware
from app.models import IngestRequest, StoreEvent, TransactionIn
from pipeline.detect import generate_events, generate_events_from_videos

ROOT = Path(__file__).resolve().parent.parent
DATASET_DIR = ROOT / "dataset"
DUMMY_DATA_DIR = DATASET_DIR / "Dummy Testing Data"
CCTV_DIR = DATASET_DIR / "CCTV Footage"
REAL_EVENTS_JSONL = DATASET_DIR / "generated_events.jsonl"
REAL_TRANSACTION_CSV = DATASET_DIR / "Transactions" / "Brigade_Bangalore_10_April_26 (1)bc6219c.csv"
STATIC_DIR = Path(__file__).resolve().parent / "static"

app = FastAPI(title="Store Intelligence Platform", version="1.0.0")
app.add_middleware(StructuredLoggingMiddleware)
app.add_exception_handler(SQLAlchemyError, db_exception_handler)
app.add_exception_handler(Exception, unhandled_exception_handler)
app.add_exception_handler(404, http_exception_handler)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.on_event("startup")
async def startup() -> None:
    init_db()
    if os.getenv("SEED_DEMO_DATA", "true").lower() == "true":
        seed_demo_data()
    if os.getenv("DEMO_EVENT_STREAM", "false").lower() == "true":
        asyncio.create_task(stream_demo_events())


@app.get("/")
def dashboard():
    return FileResponse(STATIC_DIR / "index.html")


@app.post("/events/ingest")
def ingest(payload: IngestRequest, db: Session = Depends(get_db)):
    return ingest_events(db, payload)


@app.get("/stores/{id}/metrics")
def get_metrics(id: str, db: Session = Depends(get_db)):
    return metrics(db, id)


@app.get("/stores/{id}/funnel")
def get_funnel(id: str, db: Session = Depends(get_db)):
    return funnel(db, id)


@app.get("/stores/{id}/heatmap")
def get_heatmap(id: str, db: Session = Depends(get_db)):
    return heatmap(db, id)


@app.get("/stores/{id}/anomalies")
def get_anomalies(id: str, db: Session = Depends(get_db)):
    return anomalies(db, id)


@app.get("/health")
def get_health(db: Session = Depends(get_db)):
    return health(db)


def seed_demo_data() -> None:
    events = _load_seed_events()
    with session_scope() as db:
        ingest_events(db, IngestRequest(events=[event.model_dump(mode="json") for event in events]))
        if REAL_TRANSACTION_CSV.exists():
            import_transactions_csv(db, REAL_TRANSACTION_CSV, store_id_override=events[0].store_id if events else None)
        billing_events = [
            event for event in events if event.event_type.value == "BILLING_QUEUE_JOIN" and not event.is_staff
        ][:4]
        for index, event in enumerate(billing_events, start=1):
            upsert_transaction(
                db,
                TransactionIn(
                    store_id=event.store_id,
                    transaction_id=f"DEMO_TXN_{index}_{event.visitor_id}",
                    timestamp=event.timestamp.replace(microsecond=0),
                    basket_value_inr=799 + index * 250,
                ),
            )


def _load_seed_events():
    if REAL_EVENTS_JSONL.exists():
        return [
            event
            for line in REAL_EVENTS_JSONL.read_text(encoding="utf-8").splitlines()
            if line.strip()
            for event in [StoreEvent.model_validate_json(line)]
        ]
    if os.getenv("GENERATE_CCTV_EVENTS_ON_STARTUP", "false").lower() == "true" and CCTV_DIR.exists():
        try:
            return generate_events_from_videos(CCTV_DIR, limit=int(os.getenv("CCTV_EVENT_LIMIT", "250")))
        except Exception:
            pass
    return generate_events(layout_path=DUMMY_DATA_DIR / "store_layout.json", limit=90)


async def stream_demo_events() -> None:
    await asyncio.sleep(3)
    offset = 0
    while True:
        events = generate_events(layout_path=DUMMY_DATA_DIR / "store_layout.json", limit=8, seed=9000 + offset)
        with session_scope() as db:
            ingest_events(db, IngestRequest(events=[event.model_dump(mode="json") for event in events]))
        offset += 1
        await asyncio.sleep(5)
