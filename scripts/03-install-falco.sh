#!/usr/bin/env bash
# Create the capped test namespace and install Falco, the miner rule and Sidekick.
# Extra arguments go to helm.
set -euo pipefail
source "$(dirname "$0")/env.sh"
k apply -f "$ROOT/k8s/miner-lab.yaml"
helm repo add falcosecurity https://falcosecurity.github.io/charts --force-update
helm upgrade --install falco falcosecurity/falco --version 9.2.2 \
  --kube-context "$PROFILE" -n falco --create-namespace \
  -f "$ROOT/falco/values.yaml" --set-file 'customRules.miner-rules\.yaml'="$ROOT/falco/miner-rules.yaml" \
  "$@" --wait --timeout 8m
k -n falco get pods
