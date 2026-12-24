#!/usr/bin/env bash
# Phase 1 check: the CPU cap holds, and Falco names the right pod
set -euo pipefail
source "$(dirname "$0")/env.sh"
tmp=$(mktemp -d)
cleanup() { k -n miner-lab delete pod cpu-test shell-test --ignore-not-found --grace-period=1 >/dev/null; rm -rf "$tmp"; }
trap cleanup EXIT

# Neither pod sets a limit, so the namespace default must apply. Both stop after 3 minutes.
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
    image: busybox:1.37
    command: ["sh", "-c", "$2"]
YAML
}
pod cpu-test   'for i in 1 2 3 4; do while :; do :; done & done; wait' | k apply -f -
pod shell-test 'sleep 180' | k apply -f -
k -n miner-lab wait --for=condition=Ready pod/cpu-test pod/shell-test --timeout=120s

echo "default limit on cpu-test: $(k -n miner-lab get pod cpu-test -o jsonpath='{.spec.containers[0].resources.limits.cpu}')"
if k -n miner-lab run third --image=busybox:1.37 --dry-run=server >/dev/null 2>"$tmp/quota"; then
  echo "FAIL quota: a third pod was accepted"
else
  echo "PASS quota: third pod refused: $(grep -o 'exceeded quota.*' "$tmp/quota")"
fi

# CPU measurement and alert test are independent, so they run together
( k -n miner-lab exec cpu-test -- sh -c '
    s() { echo "$(awk "/^usage_usec/{print \$2}" /sys/fs/cgroup/cpu.stat) $(cut -d" " -f1 /proc/uptime)"; }
    s; sleep 30; s' > "$tmp/cpu" ) &
cpu_job=$!
# script gives kubectl a terminal, so this counts as a shell opened in the pod
script -qec "kubectl --context $PROFILE -n miner-lab exec -it shell-test -- sh -c 'cat /etc/shadow >/dev/null; id'" /dev/null >/dev/null
sleep 8
k -n falco logs ds/falco -c falco --since=3m | grep '"output_fields"' | grep shell-test > "$tmp/alerts" || true
wait $cpu_job

awk 'NR==1{u=$1;t=$2} NR==2{c=($1-u)/1e6/($2-t); printf "%s cpu cap: cpu-test used %.3f CPU over %.0f s (limit 0.250)\n", (c<=0.27?"PASS":"FAIL"), c, $2-t}' "$tmp/cpu"
if grep -q '"k8s.pod.name":"shell-test"' "$tmp/alerts" && grep -q '"k8s.ns.name":"miner-lab"' "$tmp/alerts"; then
  echo "PASS falco: alerts name pod shell-test in miner-lab"
  grep -o '"rule":"[^"]*"' "$tmp/alerts" | sort | uniq -c
else
  echo "FAIL falco: no alert with the pod and namespace names"; head -5 "$tmp/alerts"
fi
docker stats --no-stream --format 'whole cluster right now: cpu={{.CPUPerc}} mem={{.MemUsage}}' "$PROFILE"
