"""Match captured alerts to the test pods and report which cases were detected."""
import json, sys

MINER = "Crypto Miner XMRig Detected"
alerts_file, ids_file, fixture = sys.argv[1:4]
alerts = [json.loads(l) for l in open(alerts_file) if l.startswith("{")]
ids = dict(l.split() for l in open(ids_file) if l.strip())  # pod -> container id
expected = {"by-name": True, "by-address": True, "at-start": True, "figure3": False}
failed = False
for pod, want in expected.items():
    mine = [a for a in alerts
            if ids[pod].startswith(a["output_fields"].get("container.id") or "-")]
    miner = [a for a in mine if a["rule"] == MINER]
    named = bool(miner) and all(a["output_fields"].get("k8s.pod.name") == pod
                                and a["output_fields"].get("k8s.ns.name") == "miner-lab" for a in miner)
    ok = bool(miner) == want and (named or not want)
    failed |= not ok
    detail = "miner rule fired" if miner else "miner rule did not fire"
    if miner:
        detail += ", pod and namespace " + ("filled in" if named else "MISSING")
    others = sorted({a["rule"] for a in mine} - {MINER})
    print(f"{'PASS' if ok else 'FAIL'} {pod}: {detail}; other rules: {others or 'none'}")
    if pod == "by-name" and miner and named:
        with open(fixture, "w", newline="\n") as f:
            json.dump(miner[0], f, indent=2)
            f.write("\n")
# Anything Sidekick sent that did not come from a test pod is noise worth knowing about
from collections import Counter
rest = Counter(
    (a["rule"], a["output_fields"].get("k8s.ns.name"), a["output_fields"].get("k8s.pod.name"),
     a["output_fields"].get("proc.name"))
    for a in alerts
    if not any(i.startswith(a["output_fields"].get("container.id") or "-") for i in ids.values()))
print(f"alerts from outside the test pods: {sum(rest.values())}")
for key, n in rest.most_common(8):
    print(f"  {n} x rule={key[0]!r} namespace={key[1]} pod={key[2]} process={key[3]}")
sys.exit(1 if failed else 0)
