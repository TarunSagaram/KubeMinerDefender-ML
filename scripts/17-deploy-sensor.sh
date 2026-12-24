#!/usr/bin/env bash
# Build the level 2 sensor and deploy it
set -euo pipefail
source "$(dirname "$0")/env.sh"
image=ml-sensor:0.1.0
docker build -q -t $image "$ROOT/sensor" >/dev/null
minikube -p "$PROFILE" image load $image
k apply -f "$ROOT/k8s/sensor.yaml"
k -n falco rollout restart ds/ml-sensor >/dev/null
k -n falco rollout status ds/ml-sensor --timeout=180s
