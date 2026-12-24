#!/usr/bin/env bash
# Open ("up") or close ("down") the recording lab. While it is open the webhook only logs alerts there, until "act".
set -euo pipefail
source "$(dirname "$0")/env.sh"
case "${1:-}" in
  up)
    image=ml-work:0.1.5
    docker build -q -t $image "$ROOT/ml/workloads" >/dev/null
    minikube -p "$PROFILE" image load $image
    k apply -f "$ROOT/k8s/ml-lab.yaml"
    k -n falco set env deploy/falco-webhook OBSERVE_ONLY_NAMESPACES=ml-lab ;;
  act)   # the webhook acts on alerts in the lab too
    k -n falco set env deploy/falco-webhook OBSERVE_ONLY_NAMESPACES- ;;
  down)
    k delete namespace ml-lab --ignore-not-found
    k -n falco set env deploy/falco-webhook OBSERVE_ONLY_NAMESPACES- ;;
  *) echo "usage: $0 up|act|down" >&2; exit 2 ;;
esac
k -n falco rollout status deploy/falco-webhook --timeout=180s
