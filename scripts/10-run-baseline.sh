#!/usr/bin/env bash
# Phase 4: baseline experiments, results in results/baseline/
set -euo pipefail
source "$(dirname "$0")/env.sh"
python3 -u "$ROOT/experiments/baseline.py" "$@" 2>&1 | tee "$ROOT/results/baseline/run.log"
