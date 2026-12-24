#!/usr/bin/env bash
# Build, test and deploy level 2. "shadow" (the default) only logs verdicts; "act" reports them to the webhook.
set -euo pipefail
source "$(dirname "$0")/env.sh"
mode="${1:-shadow}"; [[ $mode == shadow || $mode == act ]] || { echo "usage: $0 [shadow|act]" >&2; exit 2; }
image=ml-scorer:0.1.0
docker build -q -t $image -f "$ROOT/scorer/Dockerfile" "$ROOT" >/dev/null
docker run --rm --network=none -e PYTHONDONTWRITEBYTECODE=1 -v "$ROOT/scorer/tests:/app/tests:ro" $image \
  python -m unittest discover -s tests
minikube -p "$PROFILE" image load $image
k -n falco get secret ml-tokens >/dev/null 2>&1 ||
  k -n falco create secret generic ml-tokens --from-literal=sensor="$(openssl rand -hex 32)" --from-literal=verdict="$(openssl rand -hex 32)"
k apply -f "$ROOT/k8s/scorer.yaml"
[[ $mode == shadow ]] || k -n falco set env deploy/ml-scorer ACT=true
k -n falco rollout restart deploy/ml-scorer >/dev/null
k -n falco rollout status deploy/ml-scorer --timeout=180s
