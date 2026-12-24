#!/usr/bin/env bash
# Delete the lab cluster and rebuild the whole pipeline with the scripts alone,
# measuring the cluster before and after the defense is installed
set -euo pipefail
source "$(dirname "$0")/env.sh"
rm -f "$ROOT/results/baseline/overhead.csv"
mkdir -p "$ROOT/results/baseline"
minikube delete -p "$PROFILE"
"$ROOT/scripts/02-start-cluster.sh"
sleep 90   # let the new cluster settle
bash "$ROOT/experiments/overhead.sh" "cluster without defense"
"$ROOT/scripts/03-install-falco.sh"
"$ROOT/scripts/06-deploy-webhook.sh" & webhook=$!
"$ROOT/scripts/07-install-kyverno.sh" & kyverno=$!
wait $webhook; wait $kyverno
sleep 90
bash "$ROOT/experiments/overhead.sh" "with Falco, Sidekick, webhook and Kyverno"
