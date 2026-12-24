#!/usr/bin/env bash
# Phase 7 check: report first, then refuse in miner-lab. Leaves the policies enforced.
set -euo pipefail
source "$(dirname "$0")/env.sh"
PYTHONDONTWRITEBYTECODE=1 python3 -u "$ROOT/experiments/check_phase7.py" 2>&1 | tee "$ROOT/results/phase7-check.txt"
