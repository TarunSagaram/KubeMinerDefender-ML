#!/usr/bin/env python3
"""Observe one container for some seconds and return raw counts per 10-second window.

usage: agent.py observe POD_UID [SECONDS]     prints one JSON line per window"""
import json
import pathlib
import subprocess
import sys
import time

CGROUPS = pathlib.Path("/host/cgroup")
WINDOW = 10
HERE = pathlib.Path(__file__).resolve().parent


def find_containers(uid):
    """Cgroup folders of a pod's running containers, without the pause container."""
    pattern = uid.replace("-", "?")  # the folder name uses _ or - depending on the cgroup driver
    pods = [p for p in CGROUPS.rglob(f"*pod{pattern}*") if p.is_dir()]
    found = []
    for path in sorted({c for p in pods for c in p.iterdir() if c.is_dir()}):
        pids = (path / "cgroup.procs").read_text().split()
        if pids and pathlib.Path(f"/proc/{pids[0]}/comm").read_text().strip() != "pause":
            found.append(path)
    return found


def snapshot(path):
    """Running totals for the container: CPU, network, processes and threads."""
    stat = dict(line.split() for line in (path / "cpu.stat").read_text().splitlines())
    quota, period = (path / "cpu.max").read_text().split()
    pids = (path / "cgroup.procs").read_text().split()
    net = [0, 0]
    for pid in pids:
        try:
            rows = pathlib.Path(f"/proc/{pid}/net/dev").read_text().splitlines()[2:]
        except OSError:
            continue  # it ended a moment ago; any other process of the pod will do
        for name, values in (row.split(":", 1) for row in rows):
            if name.strip() != "lo":
                net[0] += int(values.split()[0])
                net[1] += int(values.split()[8])
        break
    return {"at": time.time(), "usage": int(stat["usage_usec"]), "user": int(stat["user_usec"]),
            "system": int(stat["system_usec"]), "throttled": int(stat.get("throttled_usec", 0)),
            "limit": None if quota == "max" else int(quota) / int(period),
            "processes": len(pids), "threads": int((path / "pids.current").read_text()),
            "rx": net[0], "tx": net[1]}


def observe(path, seconds=60):
    """Yield one raw window at a time. Tracing is attached only while this runs."""
    trace = subprocess.Popen(["bpftrace", "-q", "-f", "json", str(HERE / "trace.bt"), str(path.stat().st_ino)],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        before, maps, done = None, {}, 0
        for line in trace.stdout:
            event = json.loads(line)
            if event["type"] == "map":
                maps.update(event["data"])
                continue
            if event["type"] != "printf":
                continue
            now = snapshot(path)
            if before:  # the first interval has no starting totals
                delta = {key: now[key] - before[key]
                         for key in ("at", "usage", "user", "system", "throttled", "rx", "tx")}
                yield {**delta, "limit": now["limit"], "processes": now["processes"], "threads": now["threads"],
                       "calls": maps.get("@calls", {}), "pairs": maps.get("@pairs", {}), "cpu": maps.get("@cpu", {})}
                done += 1
                if done * WINDOW >= seconds:
                    return
            before, maps = now, {}
        raise RuntimeError(f"bpftrace stopped: {trace.stderr.read()[-500:]}")
    finally:
        trace.terminate()
        trace.wait()


if __name__ == "__main__":
    command, uid = sys.argv[1:3]
    containers = find_containers(uid)
    if command != "observe" or not containers:
        sys.exit(f"no running container found for pod {uid}")
    for window in observe(containers[0], int(sys.argv[3]) if len(sys.argv) > 3 else 60):
        print(json.dumps(window), flush=True)
