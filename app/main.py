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
from app.ingestion import ingest_events, upsert_transaction
from app.logging_config import StructuredLoggingMiddleware
from app.models import IngestRequest, TransactionIn
from pipeline.detect import generate_events

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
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
    events = generate_events(layout_path=DATA_DIR / "store_layout.json", limit=90)
    with session_scope() as db:
        ingest_events(db, IngestRequest(events=[event.model_dump(mode="json") for event in events]))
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


async def stream_demo_events() -> None:
    await asyncio.sleep(3)
    offset = 0
    while True:
        events = generate_events(layout_path=DATA_DIR / "store_layout.json", limit=8, seed=9000 + offset)
        with session_scope() as db:
            ingest_events(db, IngestRequest(events=[event.model_dump(mode="json") for event in events]))
        offset += 1
        await asyncio.sleep(5)
