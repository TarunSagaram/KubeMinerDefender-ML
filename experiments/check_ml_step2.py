#!/usr/bin/env python3
"""ML step 2 check: the sensor counts correctly, tells processes apart, detaches, and what it costs."""
import collections
import json
import re
import statistics
import subprocess
import sys
import time

import baseline as b
from check_phase5 import FAILED, node, result

GETPPID = "110"  # a system call nothing else here uses
WORKER = """
import os, time
def loop(n):
    for _ in range(40):
        for _ in range(n): os.getppid()
        time.sleep(1)
if os.fork() == 0: loop(300)
else: loop(100)
"""


def sensor_pod():
    return b.k("get", "pod", "-n", "falco", "-l", "app=ml-sensor", "--field-selector=status.phase=Running",
               "-o", "jsonpath={.items[-1:].metadata.name}").stdout.strip()


def observe(name, seconds, ns=b.NS):
    """Start observing a pod; returns the process, whose output is one JSON line per window."""
    uid = b.k("get", "pod", "-n", ns, name, "-o", "jsonpath={.metadata.uid}").stdout.strip()
    return b.spawn(b.KUBECTL + ["exec", "-n", "falco", sensor_pod(), "--", "python", "agent.py",
                                "observe", uid, str(seconds)])


def windows(proc):
    return [json.loads(line) for line in proc.stdout.read().splitlines()]


def counts():
    name = f"count-{b.RUN}"
    b.apply(b.pod(name, ["python", "-c", WORKER], image="python:3.13-slim", cpu="100m", mem="64Mi"))
    b.wait_ready([name])
    got = windows(observe(name, 20))
    per = [collections.Counter({k.split(",")[0]: v for k, v in w["calls"].items() if k.endswith("," + GETPPID)})
           for w in got]
    result(len(got) == 2, f"{len(got)} windows of 10 s arrived")
    # each loop makes its calls once a second, so an edge can move one second's worth between windows
    good = all(len(p) == 2 and abs(max(p.values()) - 3000) <= 300 and abs(min(p.values()) - 1000) <= 100 for p in per)
    result(good, f"known calls per window and process: {[sorted(p.values()) for p in per]}, expected about 1000 and 3000")
    pair = [w["pairs"].get(f"{GETPPID},{GETPPID}", 0) for w in got]
    result(all(abs(p - 3980) <= 400 for p in pair), f"same call twice in a row: {pair}, expected about 3980")
    time.sleep(1)
    left = node("ps aux | grep -c '[b]pftrace -q'")
    result(left == "0", f"nothing stays attached afterwards ({left} tracers running)")


def cost():
    server, client = f"redis-{b.RUN}", f"load-{b.RUN}"
    b.apply(b.pod(server, ["redis-server", "--save", ""], image="redis:7-alpine", cpu="250m", mem="64Mi"))
    b.apply(b.pod(client, ["sleep", "300"], image="redis:7-alpine", cpu="250m", mem="64Mi"))
    b.wait_ready([server, client])
    ip = b.k("get", "pod", "-n", b.NS, server, "-o", "jsonpath={.status.podIP}").stdout.strip()

    def rate():
        out = b.k("exec", "-n", b.NS, client, "--", "redis-benchmark", "-h", ip, "-t", "get", "-c", "5",
                  "-n", "12000", "-q").stdout
        return float(re.findall(r"([\d.]+) requests per second", out)[-1])

    rate()  # warm up
    seen = {"off": [], "on": []}
    for _ in range(3):
        seen["off"].append(rate())
        proc = observe(server, 30)
        time.sleep(5)  # compiling the trace is over by now
        seen["on"].append(rate())
        proc.kill()
        subprocess.run(["docker", "exec", "cryptojack", "pkill", "bpftrace"], capture_output=True)
        time.sleep(1)
    off, on = statistics.median(seen["off"]), statistics.median(seen["on"])
    print(f"  redis requests per second, untraced {seen['off']}, traced {seen['on']}")
    result(on >= 0.8 * off, f"redis at its CPU limit keeps {100 * on / off:.0f}% of its speed while traced")


if __name__ == "__main__":
    b.clear()
    for part in (counts, cost):
        try:
            part()
        except Exception as e:
            result(False, f"{part.__name__} broke: {type(e).__name__}: {e}")
        b.clear()
    sys.exit(1 if FAILED else 0)
