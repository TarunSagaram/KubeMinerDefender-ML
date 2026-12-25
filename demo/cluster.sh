#!/usr/bin/env bash
# Everything the demo does in Ubuntu. app.py calls it with one of the fixed words below.
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$here/../scripts/env.sh"
image=ml-work:0.1.6
step() { echo "STEP $*"; }

case "${1:-}" in
  prepare)   # prints "STEP name state", which the demo window shows as a checklist
    step docker busy
    timeout 60 bash -c 'until docker info >/dev/null 2>&1; do sleep 1; done' || { step docker failed; exit 1; }
    step docker ok; step cluster busy
    if [[ $(docker inspect -f '{{.State.Running}}' "$PROFILE" 2>/dev/null) != true ]] || ! k get node >/dev/null 2>&1; then
      echo "STARTED"
      bash "$ROOT/scripts/02-start-cluster.sh" >/dev/null 2>&1 || { step cluster failed; exit 1; }
    fi
    step cluster ok; step detectors busy
    k -n falco set env deploy/ml-scorer ACT=true >/dev/null              # verdicts count, instead of only being logged
    k -n falco set env deploy/falco-webhook OBSERVE_ONLY_NAMESPACES- >/dev/null
    for what in falco:ds/falco falco:ds/ml-sensor falco:deploy/falco-webhook falco:deploy/ml-scorer falco:deploy/prometheus \
                falco:deploy/falco-falcosidekick kyverno:deploy/kyverno-admission-controller kyverno:deploy/kyverno-cleanup-controller; do
      k -n "${what%%:*}" rollout status "${what#*:}" --timeout=240s >/dev/null 2>&1 || { step detectors failed "${what#*:}"; exit 1; }
    done
    step detectors ok; step pool busy
    if ! docker exec "$PROFILE" crictl inspecti "docker.io/library/$image" >/dev/null 2>&1; then
      docker build -q -t $image "$ROOT/ml/workloads" >/dev/null && minikube -p "$PROFILE" image load $image || { step pool failed; exit 1; }
    fi
    k apply -f "$ROOT/k8s/demo.yaml" >/dev/null || { step pool failed; exit 1; }
    k -n demo delete deploy,pod --all --grace-period=1 >/dev/null 2>&1
    k apply -f "$here/pods/pool.yaml" >/dev/null &&
      k -n demo wait --for=condition=Ready pod/pool --timeout=120s >/dev/null || { step pool failed; exit 1; }
    step pool ok ;;

  # what the window shows
  pods)    exec kubectl --context "$PROFILE" -n demo get pods --watch --output-watch-events -o json ;;
  webhook) exec kubectl --context "$PROFILE" -n falco logs -f deploy/falco-webhook --since=3s ;;
  scorer)  exec kubectl --context "$PROFILE" -n falco logs -f deploy/ml-scorer --since=3s ;;
  shares)  exec kubectl --context "$PROFILE" -n demo logs -f pod/pool --since=1s ;;
  cpu)     # read on the cluster's node, so that measuring costs the demo pods nothing
    exec docker exec "$PROFILE" sh -c 'while cat /proc/uptime; do
      grep -H usage_usec /sys/fs/cgroup/kubepods.slice/*-pod*/cpu.stat /sys/fs/cgroup/kubepods.slice/*/*-pod*/cpu.stat 2>/dev/null
      sleep 1; done' ;;

  # what the buttons do
  honest|miners|decoy) k apply -f "$here/pods/$1.yaml" ;;
  remove)  [[ ${2:-} =~ ^(report-sync|backup-job)$ ]] && k -n demo delete pod "$2" --grace-period=1 ;;
  release) [[ ${2:-} =~ ^(report-sync|backup-job|web-shop|orders-api|video-encoder|visitors)$ ]] &&
             bash "$ROOT/scripts/21-release-suspect.sh" demo "$2" ;;
  clean)   k -n demo delete deploy --all; k -n demo delete pod -l 'demo,demo!=pool' --grace-period=1 ;;
  finish)  # "finish stop" also stops the cluster
    k delete namespace demo --ignore-not-found --timeout=60s
    k -n falco set env deploy/ml-scorer ACT=false                          # back to log only, the default
    [[ ${2:-} != stop ]] || minikube stop -p "$PROFILE" ;;
  *) echo "usage: $0 prepare|pods|webhook|scorer|shares|cpu|honest|miners|decoy|remove|release|clean|finish" >&2; exit 2 ;;
esac
