#!/usr/bin/env sh
set -eu
python -m pipeline.detect --layout data/store_layout.json --output data/sample_events.jsonl --limit "${1:-120}"
