#!/usr/bin/env python3
"""Record labelled training data: every workload, many runs, random order, one file per run.

usage: record.py [RUNS] [SECONDS] [only WORKLOAD...]     finished runs are skipped, so it can be resumed"""
import concurrent.futures
import gzip
import json
import pathlib
import random
import subprocess
import sys
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "ml" / "data"
KUBECTL = ["kubectl", "--context", "cryptojack"]
NS, WORK = "ml-lab", "ml-work:0.1.4"
WARM_UP = 40   # seconds; a miner prepares its memory first
PARALLEL = 4

# name: (is it mining, group)
WORKLOADS = {
    "xmrig-pool": (1, "miner"), "xmrig-bench": (1, "miner"),
    "xmrig-slow50": (1, "miner"), "xmrig-slow25": (1, "miner"), "xmrig-slow10": (1, "miner"),
    "other-miner": (1, "unseen"), "mixed": (1, "mixed"),
    "cpuminer-pool": (1, "miner"), "own-miner": (1, "unseen"), "mixed-node": (1, "unseen-mixed"),
    "nginx": (0, "service"), "redis": (0, "service"), "postgres": (0, "service"), "api": (0, "service"), "idle": (0, "service"),
    "video": (0, "compute"), "compress": (0, "compute"), "compile": (0, "compute"),
    "science": (0, "compute"), "training": (0, "compute"), "hashing": (0, "compute"),
    "node-web": (0, "service"), "node-busy": (0, "compute"), "worker": (0, "compute"), "slow-compute": (0, "compute"),
    "batch": (0, "unseen")}


def k(*args, stdin=None, check=True, timeout=300):
    r = subprocess.run(KUBECTL + list(args), input=stdin, capture_output=True, text=True, timeout=timeout)
    if check and r.returncode:
        raise RuntimeError(f"kubectl {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout


def pod(name, image, command, args, cpu, mem="512Mi", role="load", env=()):
    k("apply", "-f", "-", stdin=json.dumps({
        "apiVersion": "v1", "kind": "Pod",
        "metadata": {"name": name, "namespace": NS, "labels": {"lab": role}},
        "spec": {"restartPolicy": "Never", "terminationGracePeriodSeconds": 0, "activeDeadlineSeconds": 900,
                 "automountServiceAccountToken": False, "enableServiceLinks": False,
                 "containers": [{"name": "main", "image": image, "imagePullPolicy": "IfNotPresent",
                                 "command": command, "args": args,
                                 "env": [{"name": n, "value": v} for n, v in env],
                                 "resources": {"limits": {"cpu": f"{cpu}m", "memory": mem},
                                               "requests": {"cpu": "20m", "memory": "32Mi"}}}]}}))
    k("wait", "-n", NS, "--for=condition=Ready", f"pod/{name}", "--timeout=180s")
    return k("get", "pod", "-n", NS, name, "-o", "jsonpath={.status.podIP}")


def start(workload, name, run, pool_ip):
    """Start a workload with settings that differ between runs. Returns those settings."""
    rng = random.Random(f"{workload}-{run}")
    cpu, threads, rate = rng.choice([100, 150, 200, 250]), rng.choice([1, 1, 2, 4]), rng.choice([3, 10, 30])
    used = {"cpu": cpu, "threads": threads, "variant": run}

    def work(*args):
        return pod(name, WORK, None, [*args, f"threads={threads}", f"variant={run}"], cpu, role="target")

    def load(image, command):
        used["rate"] = rate
        pod(f"{name}-load", image, command, None, 100, "64Mi")

    if workload == "xmrig-pool":
        work("miner", f"host={pool_ip}")
    elif workload == "xmrig-bench":
        work("miner")
    elif workload.startswith("xmrig-slow"):
        used["slow"] = int(workload[-2:]) * cpu / 1000  # percent of the pod's limit, as percent of one CPU
        work("miner", f"slow={used['slow']}", *([f"host={pool_ip}"] if run % 2 else []))
    elif workload in ("cpuminer-pool", "own-miner", "worker", "disguised", "stop-and-go", "decoy"):
        work(workload, f"host={pool_ip}")
    elif workload == "slow-compute":
        used["slow"] = max(1, round([10, 25, 50][run % 3] * cpu / 1000))
        work("slow-compute", f"slow={used['slow']}")
    elif workload == "node-busy":
        work("node", "kind=busy")
    elif workload == "batch":
        ip = pod(f"{name}-load", WORK, None, ["api"], 50, "64Mi")
        work("batch", f"host={ip}:8080")
    elif workload in ("node-web", "mixed-node"):
        ip = work("node", "kind=web") if workload == "node-web" else work("mixed-node", f"host={pool_ip}")
        load(WORK, ["python", "run.py", "http-load", f"host={ip}:8080", f"rate={rate}"])
    elif workload == "mixed":
        ip = work("mixed", f"host={pool_ip}")
        load(WORK, ["python", "run.py", "http-load", f"host={ip}:8080", f"rate={rate}"])
    elif workload == "api":
        load(WORK, ["python", "run.py", "http-load", f"host={work('api')}:8080", f"rate={rate}"])
    elif workload == "nginx":
        ip = pod(name, "nginx:stable-alpine", None, None, cpu, role="target")
        load(WORK, ["python", "run.py", "http-load", f"host={ip}", f"rate={rate * 3}"])
    elif workload == "redis":
        ip = pod(name, "redis:7-alpine", None, None, cpu, role="target")
        load("redis:7-alpine", ["sh", "-c", f"while :; do redis-benchmark -h {ip} -c {threads} -n {rate * 100} -q; sleep 1; done"])
    elif workload == "postgres":
        ip = pod(name, "postgres:17-alpine", None, None, cpu, role="target", env=[("POSTGRES_HOST_AUTH_METHOD", "trust")])
        load("postgres:17-alpine", ["sh", "-c", f"until pgbench -i -q -h {ip} -U postgres; do sleep 2; done; "
                                    f"while :; do pgbench -h {ip} -U postgres -c {threads} -R {rate} -T 60; done"])
    else:
        work(workload)
    return used


def record(workload, run, seconds, sensor, pool_ip):
    name = f"{workload}-{run}"
    target = OUT / f"{name}.json.gz"
    try:
        used = start(workload, name, run, pool_ip)
        time.sleep(WARM_UP)
        uid = k("get", "pod", "-n", NS, name, "-o", "jsonpath={.metadata.uid}")
        out = k("exec", "-n", "falco", sensor, "--", "python", "agent.py", "observe", uid, str(seconds), timeout=seconds + 90)
        windows = [json.loads(line) for line in out.splitlines()]
        phase = k("get", "pod", "-n", NS, name, "-o", "jsonpath={.status.phase}")
        if len(windows) != seconds // 10 or phase != "Running":
            raise RuntimeError(f"{len(windows)} windows, pod {phase}: {k('logs', '-n', NS, name, '--tail=3', check=False)[-300:]}")
        mining, group = WORKLOADS[workload]
        with gzip.open(target, "wt") as f:
            json.dump({"workload": workload, "run": run, "mining": mining, "group": group, "settings": used,
                       "log": k("logs", "-n", NS, name, "--tail=15", check=False), "windows": windows}, f)
        cpu = sum(w["usage"] for w in windows) / sum(w["at"] for w in windows) / 1e6
        calls = sum(sum(w["calls"].values()) for w in windows) / seconds
        return f"ok   {name}: {cpu:.3f} CPU of {used['cpu'] / 1000}, {calls:.0f} calls/s"
    except Exception as e:
        return f"FAIL {name}: {type(e).__name__} {str(e)[:400]}"
    finally:
        k("delete", "pod", "-n", NS, name, f"{name}-load", "--ignore-not-found", "--grace-period=0", "--force", check=False)


def main():
    args = sys.argv[1:]
    only = args[args.index("only") + 1:] if "only" in args else list(WORKLOADS)
    numbers = [int(a) for a in args if a.isdigit()]
    runs, seconds = (numbers + [10, 90][len(numbers):])[:2]
    OUT.mkdir(exist_ok=True)
    k("delete", "pod", "-n", NS, "--all", "--grace-period=0", "--force", check=False)
    pool_ip = None
    k("apply", "-f", "-", stdin=json.dumps({
        "apiVersion": "v1", "kind": "Pod", "metadata": {"name": "pool", "namespace": NS},
        "spec": {"containers": [{"name": "main", "image": WORK, "args": ["pool"],
                                 "resources": {"limits": {"cpu": "50m", "memory": "64Mi"}}}]}}))
    k("wait", "-n", NS, "--for=condition=Ready", "pod/pool", "--timeout=120s")
    pool_ip = k("get", "pod", "-n", NS, "pool", "-o", "jsonpath={.status.podIP}")
    sensor = k("get", "pod", "-n", "falco", "-l", "app=ml-sensor", "--field-selector=status.phase=Running",
               "-o", "jsonpath={.items[-1:].metadata.name}")
    # rounds of every workload once, each in its own random order, so slow drifts touch all of them alike
    jobs = [(w, r) for r in range(runs) for w in random.Random(r).sample(only, len(only))
            if not (OUT / f"{w}-{r}.json.gz").exists()]
    print(f"{len(jobs)} runs to record, {PARALLEL} at a time, {seconds} s each", flush=True)
    failed = 0
    lock, last = threading.Lock(), [0.0]

    def one(job):
        with lock:  # start pods a few seconds apart
            time.sleep(max(0, last[0] + 4 - time.time()))
            last[0] = time.time()
        return record(*job, seconds, sensor, pool_ip)

    with concurrent.futures.ThreadPoolExecutor(PARALLEL) as pool:
        for n, line in enumerate(pool.map(one, jobs), 1):
            failed += line.startswith("FAIL")
            print(f"[{n}/{len(jobs)}] {line}", flush=True)
    k("delete", "pod", "-n", NS, "pool", "--ignore-not-found", "--grace-period=0", "--force", check=False)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
