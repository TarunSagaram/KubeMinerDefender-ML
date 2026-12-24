#!/usr/bin/env python3
"""ML step 6: honest programs and miners run side by side while level 2 watches and only logs.

usage: ml_shadow.py [MINUTES]     writes results/ml/shadow.json"""
import collections
import json
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ml"))
import record as r  # noqa: E402

MINUTES = int(sys.argv[1]) if len(sys.argv) > 1 else 60
PODS = {"xmrig-pool": 4, "cpuminer-pool": 5, "mixed-node": 1, "nginx": 2, "redis": 4, "api": 1, "node-web": 1, "idle": 1,
        "video": 2, "compress": 3, "worker": 1, "node-busy": 1}

real = r.k


def k(*args, stdin=None, **kwargs):  # these pods live for the whole run, and share the lab's CPU and memory
    if stdin:
        spec = json.loads(stdin)
        spec["spec"]["activeDeadlineSeconds"] = MINUTES * 60 + 900
        name, limits = spec["metadata"]["name"], spec["spec"]["containers"][0]["resources"]["limits"]
        if name != "pool":
            limits.update({"cpu": "50m", "memory": "64Mi"} if name.endswith("-load") else
                          {"cpu": "100m", "memory": "384Mi" if name.startswith("xmrig") else "200Mi"})
        stdin = json.dumps(spec)
    return real(*args, stdin=stdin, **kwargs)


r.k = k
real("delete", "pod", "-n", r.NS, "--all", "--grace-period=0", "--force", check=False)
try:
    pool = r.pod("pool", r.WORK, None, ["pool"], 50, "64Mi", role="pool")
    for name, run in PODS.items():
        r.start(name, name, run, pool)
    begun = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    print("running since", begun, flush=True)
    time.sleep(MINUTES * 60)
    looks = [json.loads(line) for line in real("logs", "-n", "falco", "deploy/ml-scorer", f"--since-time={begun}").splitlines()
             if line.startswith("{")]
    dead = [line for line in real("get", "pods", "-n", r.NS, "--no-headers").splitlines() if " Running " not in line]
finally:
    real("delete", "pod", "-n", r.NS, "--all", "--grace-period=0", "--force", check=False)
looks = [e for e in looks if e["event"] == "verdict"]
table = collections.defaultdict(lambda: {"looks": 0, "called_mining": 0, "highest_score": 0.0, "by": collections.Counter()})
for e in looks:
    row = table[f"{e['namespace']}/{e['pod']}"]
    row["looks"] += 1
    row["called_mining"] += e["mining"]
    row["highest_score"] = max(row["highest_score"], *e["scores"])
    row["by"][e["reason"]] += 1
for name, row in sorted(table.items()):
    print(f"{name:32s} looks {row['looks']:3d}  called mining {row['called_mining']:3d}  highest score {row['highest_score']:.3f}  {dict(row['by'])}")
print("pods that did not survive:", dead or "none")
(ROOT / "results" / "ml" / "shadow.json").write_text(json.dumps({"minutes": MINUTES, "pods": table, "looks": looks}, indent=1))
