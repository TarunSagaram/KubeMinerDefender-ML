#!/usr/bin/env bash
# Install Kyverno 1.19.2, the last line that runs CleanupPolicy, and the paper's policy
set -euo pipefail
source "$(dirname "$0")/env.sh"
helm repo add kyverno https://kyverno.github.io/kyverno/ --force-update
helm upgrade --install kyverno kyverno/kyverno --version 3.9.2 \
  --kube-context "$PROFILE" -n kyverno --create-namespace --wait --timeout 8m >/dev/null
k apply -f "$ROOT/k8s/miner-lab.yaml" >/dev/null
k apply -f "$ROOT/k8s/kyverno-cleanup.yaml"
k -n kyverno get pods
