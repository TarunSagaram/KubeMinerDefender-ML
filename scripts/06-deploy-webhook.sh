#!/usr/bin/env bash
# Build and unit-test the webhook, load it into the cluster and deploy it
set -euo pipefail
source "$(dirname "$0")/env.sh"
image=falco-webhook:0.1.0
docker build -q -t $image "$ROOT/webhook" >/dev/null
docker run --rm --network=none -e PYTHONDONTWRITEBYTECODE=1 -v "$ROOT/webhook:/src:ro" -w /src $image \
  python -m unittest discover -s tests -v
minikube -p "$PROFILE" image load $image
k apply -f "$ROOT/k8s/miner-lab.yaml" -f "$ROOT/k8s/webhook.yaml"
k -n falco rollout restart deploy/falco-webhook   # picks up a rebuilt image with the same tag
k -n falco rollout status deploy/falco-webhook --timeout=180s
