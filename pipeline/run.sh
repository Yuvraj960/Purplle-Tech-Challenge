#!/usr/bin/env sh
set -eu
python -m pipeline.detect --video-dir "dataset/CCTV Footage" --output "dataset/generated_events.jsonl" --limit "${1:-250}"
