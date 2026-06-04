# Store Intelligence Platform

End-to-end offline retail analytics platform for converting CCTV-derived visitor events into live business metrics.

## Quick Start

```bash
docker compose up --build
```

Open:

- Dashboard: http://localhost:8000
- Health: http://localhost:8000/health
- Metrics: http://localhost:8000/stores/STORE_BLR_002/metrics

The container initializes SQLite, seeds realistic demo events, creates matching POS transactions, and optionally streams new demo events every few seconds.

## Run Locally

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload
```

## Detection Pipeline

Generate schema-valid events from the deterministic CV-lite pipeline:

```bash
python -m pipeline.detect --layout data/store_layout.json --output data/sample_events.jsonl --limit 120
```

The pipeline emits `ENTRY`, `EXIT`, `ZONE_ENTER`, `ZONE_EXIT`, `ZONE_DWELL`, `BILLING_QUEUE_JOIN`, `BILLING_QUEUE_ABANDON`, and `REENTRY` events with confidence values and staff flags.

## Feed Events Into API

```bash
curl -X POST http://localhost:8000/events/ingest ^
  -H "Content-Type: application/json" ^
  -d "{\"events\":[{\"event_id\":\"evt-demo-1\",\"store_id\":\"STORE_BLR_002\",\"camera_id\":\"CAM_ENTRY_01\",\"visitor_id\":\"VIS_DEMO\",\"event_type\":\"ENTRY\",\"timestamp\":\"2026-05-29T10:00:00Z\",\"zone_id\":\"ENTRY\",\"dwell_ms\":null,\"is_staff\":false,\"confidence\":0.93,\"metadata\":{\"session_seq\":1}}]}"
```

`POST /events/ingest` accepts up to 500 events, validates each record, deduplicates by `event_id`, and returns partial-success details.

## Tests

```bash
pip install -r requirements-dev.txt
pytest --cov=app --cov=pipeline --cov-report=term-missing
```

Coverage includes empty store, all staff, zero purchases, re-entry, idempotency, billing attribution, queue spike, dead zone, stale feed, funnel, and heatmap behavior.

## API

- `POST /events/ingest`
- `GET /stores/{id}/metrics`
- `GET /stores/{id}/funnel`
- `GET /stores/{id}/heatmap`
- `GET /stores/{id}/anomalies`
- `GET /health`

The north star metric is offline store conversion rate: converted visitors divided by unique visitors.
