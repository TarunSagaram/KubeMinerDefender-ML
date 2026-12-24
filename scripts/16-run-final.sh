#!/usr/bin/env bash
# Phase 8: delete the lab cluster, rebuild the improved system with the scripts alone,
# and repeat the experiments. Results in results/final/.
set -euo pipefail
source "$(dirname "$0")/env.sh"
export OVERHEAD_CSV="$ROOT/results/final/overhead.csv" PYTHONDONTWRITEBYTECODE=1
mkdir -p "$ROOT/results/final"
rm -f "$OVERHEAD_CSV"
minikube delete -p "$PROFILE"
"$ROOT/scripts/02-start-cluster.sh"
sleep 90   # let the new cluster settle
bash "$ROOT/experiments/overhead.sh" "cluster without defense"
"$ROOT/scripts/03-install-falco.sh"
"$ROOT/scripts/06-deploy-webhook.sh"
"$ROOT/scripts/07-install-kyverno.sh"
"$ROOT/scripts/12-install-prometheus.sh"
"$ROOT/scripts/14-install-prevention.sh" enforce
sleep 90
bash "$ROOT/experiments/overhead.sh" "with the improved defense"
python3 -u "$ROOT/experiments/check_cleanup.py" 2>&1 | tee "$ROOT/results/final/cleanup-kyverno-1.20.0.txt"
python3 -u "$ROOT/experiments/final.py" 2>&1 | tee "$ROOT/results/final/run.log"
