#!/usr/bin/env python3
"""Step 1 check, run in Ubuntu after "cluster.sh prepare": both miners meet the right end, the marked one
loses its way to the pool, and the honest pods are left alone. Prints how long each part took."""
import json
import pathlib
import subprocess
import sys
import time

CLUSTER = str(pathlib.Path(__file__).resolve().parents[1] / "cluster.sh")
KUBECTL = ["kubectl", "--context", "cryptojack"]
failed = False


def k(*args):
    return subprocess.run(KUBECTL + list(args), capture_output=True, text=True).stdout


def do(*args):
    r = subprocess.run(["bash", CLUSTER, *args], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"{args}: {r.stderr}")


def result(ok, text):
    global failed
    failed |= not ok
    print("PASS" if ok else "FAIL", text, flush=True)


def pods():
    return {p["metadata"]["labels"]["demo"]: p for p in json.loads(k("get", "pods", "-n", "demo", "-o", "json"))["items"]}


def until(done, limit):
    start = time.monotonic()
    while time.monotonic() - start < limit:
        if done():
            return time.monotonic() - start
        time.sleep(0.5)
    return None


def running(name):
    s = pods().get(name, {}).get("status", {})
    return s.get("phase") == "Running" and all(c["ready"] for c in s.get("containerStatuses", [{"ready": False}]))


def level(name):
    return pods().get(name, {}).get("metadata", {}).get("labels", {}).get("falco")


def reaches_pool():
    code = "import socket; socket.create_connection(('10.96.77.10', 443), 4); print('yes')"
    return "yes" in k("exec", "-n", "demo", "report-sync", "--", "python", "-c", code)


try:
    do("clean")
    do("honest")
    honest = ["web-shop", "orders-api", "video-encoder", "visitors"]
    took = until(lambda: all(map(running, honest)), 90)
    result(took is not None, f"honest pods running after {took or 0:.0f} s")
    time.sleep(int(sys.argv[1]) if len(sys.argv) > 1 else 60)
    do("miners")
    start = time.monotonic()
    took = until(lambda: "xmrig" not in pods() and k("get", "deploy", "-n", "demo", "xmrig", "-o", "jsonpath={.spec.replicas}") == "0", 90)
    result(took is not None, f"plain XMRig shut down and its Deployment scaled to 0 within {took or 0:.0f} s")
    until(lambda: running("report-sync"), 60)
    time.sleep(5)
    result(reaches_pool(), "before the verdict the renamed miner can reach the pool")
    until(lambda: level("report-sync"), 420)
    result(level("report-sync") == "suspect", f"renamed miner marked {level('report-sync')} after {time.monotonic() - start:.0f} s")
    result(pods()["report-sync"]["spec"]["containers"][0]["resources"]["limits"]["cpu"] == "10m", "its CPU limit is 10m")
    result(not reaches_pool(), "after the verdict it cannot open a connection to the pool")
    before = k("logs", "-n", "demo", "pool").count("share accepted")
    time.sleep(45)
    after = k("logs", "-n", "demo", "pool").count("share accepted")
    print(f"  shares accepted: {before} by the verdict, {after - before} more in the next 45 s")
    result(running("report-sync"), "it is kept, not deleted")
    do("remove", "report-sync")
    result(until(lambda: "report-sync" not in pods(), 30) is not None, "Remove deletes it")
    result("xmrig" not in pods(), "plain XMRig has not come back")
    result(all(running(n) and not level(n) for n in honest), "every honest pod is still running and unmarked")
finally:
    do("clean")
sys.exit(failed)
