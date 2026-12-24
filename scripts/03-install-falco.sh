#!/usr/bin/env bash
# Create the capped test namespace and install Falco, the miner rule and Sidekick.
# Extra arguments go to helm.
set -euo pipefail
source "$(dirname "$0")/env.sh"
k apply -f "$ROOT/k8s/miner-lab.yaml"
# Shared secret that Sidekick sends and the webhook checks. Made here, never stored in git.
k create namespace falco --dry-run=client -o yaml | k apply -f - >/dev/null
k -n falco get secret webhook-token >/dev/null 2>&1 ||
  k -n falco create secret generic webhook-token --from-literal=token="$(openssl rand -hex 32)"
token=$(k -n falco get secret webhook-token -o jsonpath='{.data.token}' | base64 -d)
helm repo add falcosecurity https://falcosecurity.github.io/charts --force-update
helm upgrade --install falco falcosecurity/falco --version 9.2.2 \
  --kube-context "$PROFILE" -n falco --create-namespace \
  -f "$ROOT/falco/values.yaml" --set-file 'customRules.miner-rules\.yaml'="$ROOT/falco/miner-rules.yaml" \
  --set-string "falcosidekick.config.webhook.customHeaders=X-Falco-Token:$token" \
  "$@" --wait --timeout 8m
k -n falco get pods
