# Design

## Architecture Overview

The platform is a single Docker-runnable FastAPI service with four layers:

1. `pipeline/` converts CCTV-style observations into structured visitor events.
2. `POST /events/ingest` validates, deduplicates, and stores events.
3. Analytics modules compute metrics, funnel, heatmap, anomalies, and feed health from durable event history.
4. A plain web dashboard polls the API every few seconds and displays live operational state.

SQLite is used for durable local storage because it keeps `docker compose up` reliable and removes external setup. SQLAlchemy isolates storage so a production database can be introduced later without changing endpoint contracts.

## Event Lifecycle

The deterministic CV-lite generator creates visitor sessions for `STORE_BLR_002`. Sessions include entry, zone movement, dwell ticks, billing joins, abandonment, exit, re-entry, staff, low-confidence detections, and queue buildup. Events are posted or seeded through the same ingest path used by external clients.

Ingest accepts batches up to 500 events. Each event is validated with Pydantic, written with a unique `event_id`, and reported as accepted, duplicate, or rejected. This makes ingestion idempotent and suitable for retrying from a detection process.

## Data Model

The event table preserves the required schema fields directly and stores flexible metadata as JSON text. POS transactions are stored separately and attributed at query time by store and timestamp proximity. A visitor present in the billing zone within five minutes before a transaction is counted as converted.

Staff records are retained for auditability but excluded from customer metrics. Re-entry events reuse the same `visitor_id`, so unique visitor counts use visitor identity sets instead of raw event counts.

## Real-Time Metrics

Metrics are computed from the latest stored events:

- Unique visitors: distinct non-staff visitors with `ENTRY` or `REENTRY`.
- Conversion rate: attributed purchasers divided by unique visitors.
- Dwell: average `ZONE_DWELL` duration by zone.
- Queue depth: open billing joins minus exits/abandons.
- Abandonment: billing abandon events divided by visitors who joined billing.

The dashboard polls these endpoints, so new ingested events become visible without a rebuild or manual refresh.

## Edge-Case Handling

Empty stores return zeroed metrics instead of errors. All-staff periods produce no customer counts. Zero-purchase stores return 0 conversion. Re-entry reuses visitor identity and does not inflate visitors. Low-confidence detections are preserved with confidence values. Stale feeds are reported when the last event is older than ten minutes.

## AI-Assisted Decisions

AI recommendation accepted: use FastAPI and Pydantic for schema-first ingestion. This was accepted because the challenge heavily scores validation, partial success, and clean endpoint behavior.

AI recommendation accepted with modification: add a deterministic event generator instead of depending on YOLO at startup. This was accepted for the default path because reliable evaluator startup matters more than heavyweight CV runtime. The code keeps a CV adapter boundary for future YOLO/OpenCV integration.

AI recommendation rejected: use a separate Postgres container. It is closer to production, but it adds setup and failure modes that do not improve the north star metric for this challenge. SQLite provides durable local state and simpler Docker execution.
