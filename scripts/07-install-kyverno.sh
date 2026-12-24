#!/usr/bin/env bash
# Install Kyverno 1.20.0 and the paper's one-minute cleanup, as a DeletingPolicy
set -euo pipefail
source "$(dirname "$0")/env.sh"
helm repo add kyverno https://kyverno.github.io/kyverno/ --force-update
helm upgrade --install kyverno kyverno/kyverno --version 3.10.0 \
  --kube-context "$PROFILE" -n kyverno --create-namespace --wait --timeout 8m >/dev/null
k apply -f "$ROOT/k8s/miner-lab.yaml" >/dev/null
k apply -f "$ROOT/k8s/kyverno-cleanup.yaml"
k -n kyverno get pods
