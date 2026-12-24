#!/usr/bin/env python3
"""ML step 7 check: the model's verdict contains a miner that the rules miss, never deletes it, and can be undone.
Needs the lab open, the webhook acting there, and the scorer deployed with "act"."""
import json
import pathlib
import subprocess
import sys
import time

import baseline as b
from check_phase5 import FAILED, events, evidence, result

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ml"))
import record as r  # noqa: E402

BAD, GOOD = f"quiet-{b.RUN}", f"video-{b.RUN}"


def state(name):
    pod = json.loads(r.k("get", "pod", "-n", r.NS, name, "-o", "json", check=False) or "{}")
    if not pod:
        return None
    limits = pod["spec"]["containers"][0]["resources"]["limits"]["cpu"]
    return pod["metadata"]["labels"].get("falco"), limits, pod["metadata"].get("annotations", {}).get("miner-response/first-signal")


def refused(token_key, rule):
    """Send an alert with one of the two tokens, from inside the scorer, where the model's token lives."""
    code = ("import os,sys,json,urllib.request as u,urllib.error as e\n"
            f"q=u.Request('http://falco-webhook:5000/falco-alert',json.dumps({{'rule':'{rule}','output_fields':"
            f"{{'k8s.ns.name':'ml-lab','k8s.pod.name':'{GOOD}'}}}}).encode(),"
            f"{{'Content-Type':'application/json','X-Falco-Token':os.environ['{token_key}']}})\n"
            "try: print(u.urlopen(q,timeout=20).status)\nexcept e.HTTPError as x: print(x.code)")
    return r.k("exec", "-n", "falco", "deploy/ml-scorer", "--", "python", "-c", code).strip()


try:
    pool = r.pod("pool", r.WORK, None, ["pool"], 50, "64Mi", role="pool")
    r.pod(BAD, r.WORK, None, ["disguised", f"host={pool}", "threads=1"], 200, role="target")
    r.pod(GOOD, r.WORK, None, ["video", "variant=1", "threads=1"], 200, role="target")
    begun = time.time()
    result(refused("ML_TOKEN", "Crypto Miner XMRig Detected") == "403", "the model's token cannot send a Falco rule")
    result(refused("SENSOR_TOKEN", "ML Mining Behaviour") == "401", "the sensor's token cannot reach the webhook")
    b.wait_until(lambda: (state(BAD) or [None])[0], 420)
    took = time.time() - begun
    label, limit, signal = state(BAD) or (None, None, None)
    rules = {e["rule"] for e in events() if e.get("pod") == BAD}
    result(rules == {"ML Mining Behaviour"}, f"only the model noticed this miner: {sorted(rules)}")
    result((label, signal) == ("suspect", "ML Mining Behaviour"), f"marked {label} by '{signal}' after {took:.0f} s")
    result(limit == "10m", f"slowed: CPU limit is now {limit}")
    saved = evidence(BAD)
    alert = json.loads(saved[0]["data"]["alert.json"]) if saved else {}
    result(len(alert.get("scores", [])) == 6, f"evidence holds the scores: {alert.get('scores')}")
    time.sleep(80)  # Kyverno's cleanup runs every minute
    result(state(BAD) is not None, "it is still there after the next cleanup run: a verdict never deletes")
    b.wait_until(lambda: any(e["event"] == "verdict" and e["pod"] == GOOD for e in
                             map(json.loads, (x for x in r.k("logs", "-n", "falco", "deploy/ml-scorer").splitlines() if x[0] == "{"))), 300)
    result((state(GOOD) or [1])[0] is None, "video encoding at full CPU was watched and left alone")
    out = subprocess.run(["bash", str(ROOT / "scripts" / "21-release-suspect.sh"), r.NS, BAD], capture_output=True, text=True)
    label, limit, signal = state(BAD) or (1, 1, 1)
    result((label, limit, signal) == (None, "200m", None), f"released: label {label}, CPU limit {limit} {out.stderr.strip()[:200]}")
finally:
    r.k("delete", "pod", "-n", r.NS, "--all", "--grace-period=0", "--force", check=False)
sys.exit(1 if FAILED else 0)
