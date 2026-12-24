#!/usr/bin/env bash
# Install the Prometheus that reports pods running hot against their own CPU limit
set -euo pipefail
source "$(dirname "$0")/env.sh"
k apply -f "$ROOT/k8s/prometheus.yaml"
k -n falco rollout restart deploy/prometheus >/dev/null
k -n falco rollout status deploy/prometheus --timeout=300s
