#!/usr/bin/env bash
# Phase 6 check: renamed miners, the suspect level and the high-CPU report
set -euo pipefail
source "$(dirname "$0")/env.sh"
PYTHONDONTWRITEBYTECODE=1 python3 -u "$ROOT/experiments/check_phase6.py" 2>&1 | tee "$ROOT/results/phase6-check.txt"
