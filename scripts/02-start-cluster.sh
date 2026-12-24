#!/usr/bin/env bash
# Start the cluster, capped at 2 CPUs and 5 GB, with Calico so network policies work
set -euo pipefail
source "$(dirname "$0")/env.sh"
minikube start -p "$PROFILE" --driver=docker --container-runtime=containerd \
  --kubernetes-version=v1.35.0 --cpus=2 --memory=5g --cni=calico
# Minikube 1.39 does not pass --cpus=2 to Docker on this machine, so set the cap here
docker update --cpus=2 --memory=5g --memory-swap=5g "$PROFILE" >/dev/null
[ "$(docker exec "$PROFILE" cat /sys/fs/cgroup/cpu.max)" = "200000 100000" ] || { echo "CPU cap not applied" >&2; exit 1; }
k wait --for=condition=Ready node --all --timeout=300s
k -n kube-system rollout status ds/calico-node --timeout=300s
docker inspect "$PROFILE" --format 'cluster cap: NanoCpus={{.HostConfig.NanoCpus}} Memory={{.HostConfig.Memory}}'
