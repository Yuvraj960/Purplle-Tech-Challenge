# Store Intelligence Platform - Agent Instructions

## 1. Introduction

### Business Problem

Apex Retail operates 40 physical stores across 8 cities.

Their online channel has mature analytics that tracks every user interaction, but their offline stores are a data blind spot.

The goal is to transform raw CCTV footage into actionable store intelligence that measures customer behavior, operational efficiency, and offline conversion performance.

---

### What We Are Building

Build an end-to-end Store Intelligence Platform that converts raw CCTV footage into real-time business analytics.

Pipeline:

Raw CCTV Footage
→ Detection & Tracking Layer
→ Event Stream
→ Intelligence API
→ Live Dashboard

The system must:

- Detect and track visitors
- Distinguish customers from staff
- Identify entries, exits, movement, and dwell behavior
- Handle re-identification across cameras and sessions
- Generate structured behavioral events
- Compute business metrics in real time
- Detect operational anomalies
- Provide analytics through REST APIs
- Visualize live metrics

---

### Dataset

Input package contains:

#### CCTV Clips

For each store:

- Entry camera
- Main floor camera
- Billing area camera

Characteristics:

- 20 minutes per clip
- 1080p @ 15 FPS
- Face blurred
- No audio
- Realistic retail environment

#### Store Layout

`store_layout.json`

Contains:

- Store IDs
- Zone definitions
- Camera coverage mappings
- Operating hours

#### POS Transactions

`pos_transactions.csv`

Schema:

```csv
store_id, transaction_id, timestamp, basket_value_inr
```

Contains transaction timestamps but no customer identifiers.

Purchase attribution must be inferred using:

- Store ID
- Time proximity

A visitor who was present in the billing zone within 5 minutes before a transaction is considered converted.

#### Sample Events

`sample_events.jsonl`

Reference output schema for validation.

---

## 2. System Architecture

### Stage 1: Detection Layer

Responsibilities:

- Detect people
- Track movement
- Determine entry vs exit direction
- Assign visitor session identifiers
- Detect zone transitions
- Classify staff vs customers
- Produce structured events

Output:

Structured event stream.

---

### Stage 2: Event Stream

Responsibilities:

- Define event schema
- Emit structured events
- Support all downstream analytics requirements

The event schema must support:

- Metrics
- Funnel calculations
- Heatmaps
- Anomaly detection
- Session reconstruction

---

### Stage 3: Intelligence API

Responsibilities:

- Ingest events
- Validate events
- Deduplicate events
- Compute metrics
- Detect anomalies
- Expose analytics endpoints

Must operate in real time.

---

### Stage 4: Live Dashboard

Responsibilities:

Display at least one store metric updating continuously as new events arrive.

Dashboard may be:

- Terminal-based
- Web-based

Web UI is preferred.

---

# 3. Detection Requirements (Deliverable A)

## Required Event Schema

```json
{
  "event_id": "uuid-v4",
  "store_id": "STORE_BLR_002",
  "camera_id": "CAM_ENTRY_01",
  "visitor_id": "VIS_c8a2f1",
  "event_type": "ZONE_DWELL",
  "timestamp": "2026-03-03T14:22:10Z",
  "zone_id": "SKINCARE",
  "dwell_ms": 8400,
  "is_staff": false,
  "confidence": 0.91,
  "metadata": {
    "queue_depth": null,
    "sku_zone": "MOISTURISER",
    "session_seq": 5
  }
}
```

---

## Event Types

### ENTRY

Visitor enters store.

Requirements:

- Detect inbound direction
- Start new visitor session
- Generate visitor_id

---

### EXIT

Visitor leaves store.

Requirements:

- Detect outbound direction
- Close visitor session

---

### ZONE_ENTER

Visitor enters a zone.

---

### ZONE_EXIT

Visitor exits a zone.

---

### ZONE_DWELL

Visitor remains in a zone continuously.

Requirements:

- Emit every 30 seconds of continuous dwell

---

### BILLING_QUEUE_JOIN

Visitor joins billing queue.

Requirements:

- Populate queue_depth metadata

---

### BILLING_QUEUE_ABANDON

Visitor leaves billing queue before conversion.

Requires POS correlation.

---

### REENTRY

Previously observed visitor returns after exit.

Must reuse identity through re-identification.

---

## Detection Edge Cases

The system must explicitly handle:

### Group Entry

Multiple customers entering together.

Requirement:

- Count individuals, not groups

---

### Staff Movement

Store staff move throughout all zones.

Requirement:

- Flag staff
- Exclude staff from customer analytics

---

### Re-entry

Customers may leave and return.

Requirement:

- Emit REENTRY
- Avoid inflating visitor counts

---

### Partial Occlusion

Customers may be partially hidden.

Requirement:

- Degrade confidence gracefully
- Do not silently fail

---

### Billing Queue Buildup

Queues form and dissolve dynamically.

Requirement:

- Track queue depth
- Detect abandonment

---

### Empty Store Periods

No customers for extended periods.

Requirement:

- Metrics remain valid
- System does not crash

---

### Camera Overlap

Visitors may appear in multiple cameras.

Requirement:

- Cross-camera deduplication
- Avoid double counting

---

## Detection Constraints

The solution should:

- Preserve low-confidence detections
- Emit confidence values
- Generate globally unique event IDs
- Produce schema-compliant events
- Maintain accurate timestamps
- Exclude staff from customer metrics

---

# 4. Intelligence API (Deliverable B)

## POST /events/ingest

Purpose:

Ingest event batches.

Requirements:

- Accept up to 500 events
- Validate schema
- Deduplicate by event_id
- Be idempotent
- Support partial success
- Return structured errors

---

## GET /stores/{id}/metrics

Returns:

- Unique visitors
- Conversion rate
- Average dwell per zone
- Queue depth
- Abandonment rate

Requirements:

- Exclude staff
- Support zero-purchase stores
- Real-time calculations

---

## GET /stores/{id}/funnel

Returns funnel:

Entry
→ Zone Visit
→ Billing Queue
→ Purchase

Requirements:

- Session-based calculations
- Re-entry must not inflate counts
- Include drop-off percentages

---

## GET /stores/{id}/heatmap

Returns:

- Zone visit frequency
- Average dwell time
- Normalized scores (0-100)

Requirements:

- Include data_confidence flag when session count < 20

---

## GET /stores/{id}/anomalies

Detect:

### Queue Spike

Abnormally large queue.

### Conversion Drop

Below normal conversion performance.

Comparison baseline:

- Previous 7-day average

### Dead Zone

No activity in a zone for 30 minutes.

Requirements:

Each anomaly must contain:

- Severity
  - INFO
  - WARN
  - CRITICAL
- suggested_action

---

## GET /health

Returns:

- Service status
- Last event timestamp per store

Requirements:

Generate:

`STALE_FEED`

When event lag exceeds:

- 10 minutes

---

# 5. Production Requirements (Deliverable C)

The platform must be production-aware.

## Deployment

Requirement:

```bash
docker compose up
```

Must start the entire system.

No manual setup beyond cloning.

---

## Structured Logging

Every request should log:

- trace_id
- store_id
- endpoint
- latency_ms
- event_count (ingest)
- status_code

---

## Idempotency

Calling:

POST /events/ingest

multiple times with identical payloads must not create duplicates.

---

## Graceful Degradation

When dependencies fail:

Example:

Database unavailable

Response:

- HTTP 503
- Structured error body

Never expose raw stack traces.

---

## Testing Requirements

Minimum coverage target:

- >70%

Required edge-case coverage:

- Empty store
- All staff
- Zero purchases
- Re-entry behavior

---

## Documentation Requirements

README must explain:

- Setup
- Running detection pipeline
- Event generation
- Feeding events into API

---

# 6. AI Engineering Requirements (Deliverable D)

AI usage must be intentional, documented, and auditable.

## Required Documentation

### DESIGN.md

Must include:

#### Architecture Overview

System design explanation.

#### AI-Assisted Decisions

Document:

- AI recommendations received
- Decisions accepted
- Decisions rejected
- Rationale

Include at least 2–3 meaningful examples.

---

### CHOICES.md

Document:

#### Decision 1

Detection model selection.

Include:

- Options considered
- AI recommendations
- Final choice
- Justification

#### Decision 2

Event schema design.

Include:

- Alternatives considered
- AI recommendations
- Final rationale

#### Decision 3

API architecture decision.

Include:

- Alternatives considered
- AI recommendations
- Final rationale

---

### Test Files

Each test file must include:

```python
# PROMPT:
# ...

# CHANGES MADE:
# ...
```

Document:

- AI-generated prompt
- Human modifications

---

## AI Usage Constraints

The system should demonstrate:

- AI-assisted model evaluation
- AI-assisted architecture exploration
- AI-assisted edge-case reasoning
- Critical evaluation of AI outputs
- Explicit documentation of disagreements with AI recommendations

The system must not:

- Use generic AI-generated documentation
- Ignore edge cases
- Claim coverage without meaningful tests

---

# 7. Live Dashboard (Deliverable E)

The dashboard must prove that:

- Detection pipeline is connected to API
- Metrics update continuously as events arrive

Accepted formats:

- Terminal dashboard
- Web dashboard

Preferred:

- Web dashboard

---

# 8. Acceptance Gate (Mandatory Constraints)

The solution is valid only if all conditions are satisfied.

## System Startup

```bash
docker compose up
```

starts the platform successfully.

---

## Event Generation

Detection pipeline produces valid events from CCTV clips.

---

## Event Ingestion

POST /events/ingest accepts events without server errors.

---

## Metrics Endpoint

The following endpoint returns valid JSON:

```http
GET /stores/STORE_BLR_002/metrics
```

---

## Documentation

Both files must exist:

- DESIGN.md
- CHOICES.md

Each must contain meaningful technical reasoning.

---

# 9. Required Submission Structure

Recommended repository structure:

```text
store-intelligence/
├── pipeline/
│   ├── detect.py
│   ├── tracker.py
│   ├── emit.py
│   └── run.sh
│
├── app/
│   ├── main.py
│   ├── models.py
│   ├── ingestion.py
│   ├── metrics.py
│   ├── funnel.py
│   ├── anomalies.py
│   └── health.py
│
├── tests/
│   ├── test_pipeline.py
│   ├── test_metrics.py
│   └── test_anomalies.py
│
├── docs/
│   ├── DESIGN.md
│   └── CHOICES.md
│
├── docker-compose.yml
└── README.md
```

Required artifacts:

- Source code
- Docker deployment
- README.md
- DESIGN.md
- CHOICES.md
- Test suite
- Optional live dashboard

---

# 10. North Star Metric

## Offline Store Conversion Rate

```text
Conversion Rate =
Visitors Who Purchased
/
Total Unique Visitors
```

Every design decision should improve:

1. Accuracy of this metric
2. Actionability of this metric

---

## Business Questions the Platform Must Answer

### How many visitors came today and how many purchased?

Use:

- Detection pipeline
- Metrics endpoint

---

### Where are customers dropping off?

Use:

- Funnel endpoint

---

### Which zones receive attention but fail to convert?

Use:

- Heatmap
- Funnel analytics

---

### Is a billing queue building right now?

Use:

- Anomaly detection

---

### Is conversion performance deteriorating?

Use:

- Conversion-drop anomaly

---

### Are store feeds healthy?

Use:

- Health endpoint
- STALE_FEED detection