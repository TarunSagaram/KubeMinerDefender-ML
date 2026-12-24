#!/usr/bin/env python3
"""ML step 8: which of the two levels sees each attack? Both report, and the webhook only logs in this
namespace, so one run shows rules only, model only and both. The sweep is shortened to minutes for this.

usage: ml_attack.py [ROUNDS] [PROGRAM...]     writes results/ml/attacks.json; with programs named, replaces only their rows"""
import json
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ml"))
import record as r  # noqa: E402

ROUNDS = int(sys.argv[1]) if len(sys.argv) > 1 else 3
MINERS = ["xmrig-pool", "disguised", "xmrig-slow10", "mixed-node", "own-miner", "stop-and-go", "decoy"]
HONEST = ["nginx", "video", "worker", "node-busy"]
ONLY = sys.argv[2:] or MINERS + HONEST
SAVED = ROOT / "results" / "ml" / "attacks.json"
LIMIT = 25 * 60
real = r.k


def k(*args, stdin=None, **kwargs):
    if stdin:
        spec = json.loads(stdin)
        spec["spec"]["activeDeadlineSeconds"] = LIMIT + 300
        name, limits = spec["metadata"]["name"], spec["spec"]["containers"][0]["resources"]["limits"]
        big = name.startswith(("xmrig", "disguised", "stop", "decoy"))
        main = spec["spec"]["containers"][0]
        if name.startswith("xmrig-slow10"):  # a tenth of the pod's limit, as cpulimit counts it: 1% of one CPU
            main["args"] = ["slow=1" if a.startswith("slow=") else a for a in main["args"]]
        if name != "pool":
            limits.update({"cpu": "50m", "memory": "64Mi"} if name.endswith("-load") else
                          {"cpu": "100m", "memory": "360Mi" if big else "384Mi" if name.startswith("video") else "128Mi"})
        stdin = json.dumps(spec)
    return real(*args, stdin=stdin, **kwargs)


def lines(deployment, since):
    out = real("logs", "-n", "falco", f"deploy/{deployment}", f"--since-time={since}")
    return [json.loads(line) for line in out.splitlines() if line.startswith("{")]


r.k = k
rows = [x for x in json.loads(SAVED.read_text()) if x["program"] not in ONLY] if sys.argv[2:] else []
for n in range(ROUNDS):
    real("delete", "pod", "-n", r.NS, "--all", "--grace-period=0", "--force", check=False)
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    pool = r.pod("pool", r.WORK, None, ["pool"], 50, "64Mi", role="pool")
    started = {}
    for name in ONLY:
        r.start(name, f"{name}-{n}", n, pool)
        started[name] = time.time()
    begun, gone = time.time(), set()
    while time.time() - begun < LIMIT:
        time.sleep(20)
        verdicts = {}
        for e in lines("ml-scorer", since):
            if e["event"] == "verdict" and e["pod"].endswith(f"-{n}"):
                verdicts.setdefault(e["pod"][:-2], e)
        for name in [x for x in verdicts if x not in gone and time.time() - started[x] > 240]:
            gone.add(name)  # its answer is known; make room for the next look
            real("delete", "pod", "-n", r.NS, f"{name}-{n}", f"{name}-{n}-load", "--ignore-not-found",
                 "--grace-period=0", "--force", check=False)
        if len(verdicts) == len(started) and time.time() - begun > 240:
            break
    alerts = {}
    for e in lines("falco-webhook", since):
        if e["event"] == "observed" and e["rule"] != "ML Mining Behaviour":
            alerts.setdefault(e["pod"], set()).add(e["rule"])
    for name in started:
        v = verdicts.get(name)
        rows.append({"program": name, "mining": name in MINERS, "round": n, "rules": sorted(alerts.get(f"{name}-{n}", ())),
                     "model": v and v["mining"], "scores": v and v["scores"], "reason": v and v["reason"]})
        print(f"round {n + 1} {name:14s} rules {'yes' if rows[-1]['rules'] else 'no ':3s}  model "
              f"{'not watched' if not v else 'yes' if v['mining'] else 'no'}  {v and v['scores']}", flush=True)
    real("delete", "pod", "-n", r.NS, "--all", "--grace-period=0", "--force", check=False)
    SAVED.write_text(json.dumps(rows, indent=1))
print()
for name in MINERS + HONEST:
    mine = [x for x in rows if x["program"] == name]
    rules, model = [sum(bool(x[key]) for x in mine) for key in ("rules", "model")]
    both = sum(bool(x["rules"] or x["model"]) for x in mine)
    print(f"{name:14s} {'miner ' if name in MINERS else 'honest'}  rules {rules}/{len(mine)}  model {model}/{len(mine)}  together {both}/{len(mine)}")
