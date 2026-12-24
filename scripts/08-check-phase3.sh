#!/usr/bin/env bash
# Phase 3 check: a harmless miner stand-in is labelled and deleted, and nothing else is
set -uo pipefail   # no -e: a blocked or missing thing is a result, not a reason to stop
source "$(dirname "$0")/env.sh"
tmp=$(mktemp -d); failed=0; pf=
cleanup() {
  [ -n "$pf" ] && kill $pf 2>/dev/null
  k -n miner-lab delete pod miner shell bystander prelabelled --ignore-not-found --grace-period=1 >/dev/null
  rm -rf "$tmp"
}
trap cleanup EXIT
result() { if [ "$1" = 0 ]; then echo "PASS $2"; else echo "FAIL $2"; failed=1; fi; }
label() { k -n miner-lab get pod "$1" -o jsonpath='{.metadata.labels.falco}' 2>/dev/null || true; }
exists() { k -n miner-lab get pod "$1" >/dev/null 2>&1; }

pod() { cat <<YAML
apiVersion: v1
kind: Pod
metadata: {name: $1, namespace: miner-lab, labels: {$2}}
spec:
  activeDeadlineSeconds: 180
  restartPolicy: Never
  terminationGracePeriodSeconds: 1
  containers:
  - name: main
    image: debian:bookworm-slim
    resources:
      limits: {cpu: 100m, memory: 64Mi}
    command: ["sleep", "180"]
YAML
}
for p in miner shell bystander; do pod $p "app: test" | k apply -f - >/dev/null; done
k -n miner-lab wait --for=condition=Ready pod/miner pod/shell pod/bystander --timeout=180s >/dev/null || exit 1
pod prelabelled "falco: miner" | k apply -f - >/dev/null   # the paper's cleanup-only test

# The pod writes down when it starts the stand-in. Falco's own timestamps are not used for
# timing: under WSL2 they were measured about 24 s behind the clock.
k -n miner-lab exec miner -- sh -c 'cp /bin/sleep /tmp/xmrig && date +%s.%N && exec /tmp/xmrig 150' >"$tmp/start" 2>/dev/null &
script -qec "kubectl --context $PROFILE -n miner-lab exec -it shell -- sh -c id" /dev/null >/dev/null

# Kyverno may delete the pod soon after the label appears, so read the webhook log as well
for _ in $(seq 60); do
  k -n falco logs -l app=falco-webhook --tail=-1 --since=3m | grep -q '"event": "labelled".*"pod": "miner"' && break
  sleep 0.5
done
k -n falco logs -l app=falco-webhook --tail=-1 --since=3m > "$tmp/log"
grep -q '"event": "labelled".*"pod": "miner"' "$tmp/log"; result $? "miner stand-in was labelled by the webhook" 

# Fake alerts that reach the webhook (a port-forward is not subject to the network policy)
sed 's/"by-name"/"bystander"/' "$ROOT/webhook/tests/fixtures/miner-alert.json" > "$tmp/fake.json"
k -n falco port-forward svc/falco-webhook 15000:5000 >/dev/null 2>&1 & pf=$!
sleep 3
post() { curl -s -o /dev/null -w '%{http_code}' --max-time 5 -H 'Content-Type: application/json' "$@" --data-binary "@$tmp/fake.json" http://127.0.0.1:15000/falco-alert || true; }
none=$(post); wrong=$(post -H 'X-Falco-Token: guess')
[ "$none" = 401 ] && [ "$wrong" = 401 ]; result $? "fake alert refused: no token got $none, wrong token got $wrong"

# Fake alert from another pod: the network policy should stop the connection itself
ip=$(k -n falco get svc falco-webhook -o jsonpath='{.spec.clusterIP}')
tcp() { k -n miner-lab exec bystander -- timeout 5 bash -c "exec 3<>/dev/tcp/$1/$2" >/dev/null 2>&1; }
control=0; tcp kubernetes.default.svc 443 || control=$?
blocked=0; tcp "$ip" 5000 || blocked=$?
[ $control = 0 ] && [ $blocked != 0 ]; result $? "another pod cannot reach the webhook (its connection to the API server works: exit $control, to the webhook: exit $blocked)"

k -n miner-lab wait --for=delete pod/miner --timeout=120s >/dev/null 2>&1; gone=$(date +%s.%N)
k -n miner-lab wait --for=delete pod/prelabelled --timeout=90s >/dev/null 2>&1
! exists miner; result $? "miner stand-in was deleted"
! exists prelabelled; result $? "pre-labelled pod was deleted"
exists shell && [ -z "$(label shell)" ]; result $? "pod with only a shell alert was left alone"
exists bystander && [ -z "$(label bystander)" ]; result $? "pod named in the fake alerts was left alone"

python3 - "$tmp/log" "$(cat "$tmp/start")" "$gone" <<'PY'
import json, sys
from datetime import datetime
t = lambda s: datetime.fromisoformat(s).timestamp()
rows = [json.loads(l) for l in open(sys.argv[1]) if l.startswith('{"at"')]
m = {r["event"]: r for r in rows if r.get("pod") == "miner"}
if "labelled" in m:
    got, done = m["received"], m["labelled"]
    start, gone = float(sys.argv[2]), float(sys.argv[3])
    print(f"process start to webhook: {1000*(t(got['at'])-start):.0f} ms")
    print(f"label delay (webhook receives to pod patched): {1000*(t(done['at'])-t(got['at'])):.0f} ms")
    print(f"process start to pod gone: {gone-start:.0f} s")
PY
exit $failed
