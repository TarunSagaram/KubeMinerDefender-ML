#!/usr/bin/env bash
# Phase 2 check: harmless miner stand-ins reach the webhook address with pod and namespace names
set -euo pipefail
source "$(dirname "$0")/env.sh"
# Its capture pod takes the webhook's Service name, so it must not run once the webhook is deployed
if k -n falco get deploy falco-webhook >/dev/null 2>&1; then
  echo "The webhook is deployed. Run this check on a cluster without it." >&2; exit 1
fi
tmp=$(mktemp -d)
cleanup() {
  k -n miner-lab delete pod by-name by-address figure3 at-start --ignore-not-found --grace-period=1 >/dev/null
  k delete -f "$ROOT/k8s/alert-capture.yaml" --ignore-not-found >/dev/null
  rm -rf "$tmp"
}
trap cleanup EXIT

k apply -f "$ROOT/k8s/alert-capture.yaml" >/dev/null
k -n falco wait --for=condition=Ready pod/alert-capture --timeout=180s >/dev/null

# Stand-ins are only "sleep" and "true". All stop after 3 minutes.
pod() { cat <<YAML
apiVersion: v1
kind: Pod
metadata: {name: $1, namespace: miner-lab}
spec:
  activeDeadlineSeconds: 180
  restartPolicy: Never
  terminationGracePeriodSeconds: 1
  containers:
  - name: main
    image: debian:bookworm-slim
    resources:
      limits: {cpu: 100m, memory: 64Mi}
    command: ["sh", "-c", "$2"]
YAML
}
for p in by-name by-address figure3; do pod $p 'exec sleep 180' | k apply -f - >/dev/null; done
# Here the stand-in starts the moment the container does, before pod details may be cached
pod at-start 'cp /bin/sleep /tmp/xmrig && exec /tmp/xmrig 120' | k apply -f - >/dev/null
k -n miner-lab wait --for=condition=Ready pod/by-name pod/by-address pod/figure3 pod/at-start --timeout=180s >/dev/null

x() { k -n miner-lab exec "$1" -- "${@:2}"; }
x by-name    sh -c 'cp /bin/sleep /tmp/xmrig && /tmp/xmrig 2' &
x by-address sh -c 'true' stratum+tcp://pool.invalid:3333 &
x figure3    bash -c 'exec -a xmrig sleep 2' &     # the command in the paper's Figure 3
wait
sleep 10

for p in by-name by-address figure3 at-start; do
  echo "$p $(k -n miner-lab get pod $p -o jsonpath='{.status.containerStatuses[0].containerID}' | sed 's|.*//||')"
done > "$tmp/ids"
k -n falco logs alert-capture > "$tmp/alerts"
echo "alerts received from Sidekick: $(grep -c '^{' "$tmp/alerts" || true)"
python3 "$ROOT/scripts/check_alerts.py" "$tmp/alerts" "$tmp/ids" "$ROOT/webhook/tests/fixtures/miner-alert.json"
