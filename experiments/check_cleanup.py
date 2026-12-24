#!/usr/bin/env python3
"""Which labelled pods does the one-minute cleanup remove? Run under each Kyverno version."""
import sys
import time

import baseline as b

CASES = {"miner": ("miner-lab", "miner"), "suspect": ("miner-lab", "suspect"),
         "plain": ("miner-lab", None), "outside": (b.OUTSIDE, "miner")}

b.clear()
b.apply({"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": b.OUTSIDE}})
time.sleep(3)
names = {}
for role, (ns, label) in CASES.items():
    names[role] = f"{role}-{b.RUN}"
    obj = b.pod(names[role], ["sleep", "250"], ns=ns)
    if label:
        obj["metadata"]["labels"]["falco"] = label
    b.apply(obj)
watch = b.Watch()
time.sleep(135)  # two scheduled runs
removed = sorted(role for role, name in names.items() if name in watch.gone)
watch.stop()
b.clear()
b.k("delete", "namespace", b.OUTSIDE, "--ignore-not-found", check=False)
image = b.k("get", "deploy", "-n", "kyverno", "kyverno-cleanup-controller", "-o",
            "jsonpath={.spec.template.spec.containers[0].image}").stdout
print(f"cleanup controller: {image}")
print(f"removed: {', '.join(removed) or 'none'}")
print(f"kept: {', '.join(sorted(set(CASES) - set(removed)))}")
sys.exit(0 if removed == ["miner"] else 1)
