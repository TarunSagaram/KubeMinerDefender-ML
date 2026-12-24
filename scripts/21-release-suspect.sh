#!/usr/bin/env bash
# Undo containment of a pod that turned out to be innocent: give its CPU back and remove the label.
# usage: 21-release-suspect.sh NAMESPACE POD        (cluster administrators only)
set -euo pipefail
source "$(dirname "$0")/env.sh"
ns="$1"; pod="$2"
level=$(k -n "$ns" get pod "$pod" -o jsonpath='{.metadata.labels.falco}')
[[ $level == suspect ]] || { echo "$ns/$pod is not a suspect (label: ${level:-none})" >&2; exit 1; }
uid=$(k -n "$ns" get pod "$pod" -o jsonpath='{.metadata.uid}')
# the evidence holds the pod as it was before containment; use the oldest one for this very pod
before=$(k -n falco get configmap -l "miner-evidence=true,pod-namespace=$ns" --sort-by=.metadata.creationTimestamp -o json |
  python3 -c '
import json, sys
for item in json.load(sys.stdin)["items"]:
    pod = json.loads(item["data"]["pod.json"])
    if pod["metadata"]["uid"] == sys.argv[1]:
        print(json.dumps({"spec": {"containers": [{"name": c["name"], "resources": {k: {"cpu": v["cpu"]}
              for k, v in c.get("resources", {}).items() if k in ("limits", "requests") and "cpu" in v}}
              for c in pod["spec"]["containers"]]}}))
        break
' "$uid")
if [[ -n $before ]]; then k -n "$ns" patch pod "$pod" --subresource resize -p "$before"
else echo "no evidence found, CPU limit left as it is" >&2; fi
k -n "$ns" label pod "$pod" falco-
k -n "$ns" annotate pod "$pod" miner-response/first-signal-
