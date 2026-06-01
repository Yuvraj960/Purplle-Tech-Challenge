# Choices

## Decision 1: Detection Model Selection

Options considered:

- YOLOv8 or similar detector with OpenCV tracking.
- Classical OpenCV background subtraction and contour tracking.
- Deterministic CV-lite session generator with a pluggable adapter.

AI recommendation: use YOLO/OpenCV for realism, but keep a deterministic fallback for reliable demos.

Final choice: deterministic CV-lite generator as the default, with a `CVAdapter` placeholder for real model integration.

Justification: the challenge acceptance gate requires a working deliverable from `docker compose up`. Real CCTV files and GPU availability are unknown. The chosen path demonstrates event semantics, edge cases, analytics, and real-time dashboard behavior while preserving a clean place to add real detection.

## Decision 2: Event Schema Design

Options considered:

- Store only the required schema fields.
- Normalize sessions, zones, and queue state into separate tables.
- Preserve the required schema and use metadata for extensibility.

AI recommendation: preserve the required schema exactly and keep metadata flexible.

Final choice: store required event fields directly and serialize metadata as JSON text.

Justification: downstream metrics need fast access to store, visitor, event type, zone, timestamps, staff flag, confidence, and dwell. Metadata keeps queue depth, sequence, direction, and occlusion details without schema churn.

## Decision 3: API Architecture

Options considered:

- FastAPI with SQLite.
- Flask with manual validation.
- FastAPI with Postgres and a worker process.

AI recommendation: FastAPI with Pydantic for validation and SQLite for a reliable single-container challenge submission.

Final choice: FastAPI, Pydantic, SQLAlchemy, SQLite, and a static dashboard served by the app.

Justification: this minimizes operational risk and still demonstrates production-aware behavior: idempotent ingest, structured errors, structured logs, health checks, Docker startup, and testability.
