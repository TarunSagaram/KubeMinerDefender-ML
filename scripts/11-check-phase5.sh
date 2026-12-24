#!/usr/bin/env bash
# Phase 5 check: containment, evidence and owner
set -euo pipefail
source "$(dirname "$0")/env.sh"
PYTHONDONTWRITEBYTECODE=1 python3 -u "$ROOT/experiments/check_phase5.py" 2>&1 | tee "$ROOT/results/phase5-check.txt"
