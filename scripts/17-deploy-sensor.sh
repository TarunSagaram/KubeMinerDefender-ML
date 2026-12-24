#!/usr/bin/env bash
# Build the level 2 sensor and deploy it
set -euo pipefail
source "$(dirname "$0")/env.sh"
image=ml-sensor:0.1.0
docker build -q -t $image "$ROOT/sensor" >/dev/null
minikube -p "$PROFILE" image load $image
# one token for sensor and scorer to talk, one that lets the scorer send only its verdict
k -n falco get secret ml-tokens >/dev/null 2>&1 ||
  k -n falco create secret generic ml-tokens --from-literal=sensor="$(openssl rand -hex 32)" --from-literal=verdict="$(openssl rand -hex 32)"
k apply -f "$ROOT/k8s/sensor.yaml"
k -n falco rollout restart ds/ml-sensor >/dev/null
k -n falco rollout status ds/ml-sensor --timeout=180s
