#!/usr/bin/env bash
# Prevention policies. Without an argument they only report; "enforce" also refuses pods in miner-lab.
set -euo pipefail
source "$(dirname "$0")/env.sh"
k apply -f "$ROOT/k8s/miner-lab.yaml" >/dev/null
k apply -f "$ROOT/k8s/protect-labels.yaml"
k apply -f "$ROOT/k8s/prevention-audit.yaml"
if [ "${1:-}" = enforce ]; then
  k apply -f "$ROOT/k8s/prevention-enforce.yaml"
fi
k get validatingpolicies.policies.kyverno.io
