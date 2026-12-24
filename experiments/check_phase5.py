#!/usr/bin/env python3
"""Phase 5 check: a detected miner is slowed, isolated and recorded, and its Deployment stays down.
Stand-ins only: sleep, or an empty loop in a pod limited to 0.25 CPU."""
import json
import subprocess
import sys
import time

import baseline as b

FAILED = []


def result(ok, text):
    print(("PASS " if ok else "FAIL ") + text, flush=True)
    if not ok:
        FAILED.append(text)


def node(command):
    """Run a command on the cluster node, so that reading costs the miner pod nothing."""
    return subprocess.run(["docker", "exec", "cryptojack", "sh", "-c", command],
                          capture_output=True, text=True, timeout=30).stdout.strip()


def cgroup(name):
    uid = b.k("get", "pod", "-n", b.NS, name, "-o", "jsonpath={.metadata.uid}").stdout.strip()
    pattern = uid.replace("-", "?")  # the folder name uses _ or - depending on the cgroup driver
    return node(f"find /sys/fs/cgroup -type d -name '*pod{pattern}*' | head -1")


def usage(path):
    out = node(f"grep usage_usec {path}/cpu.stat 2>/dev/null")
    return int(out.split()[1]) / 1e6 if out else None


def events():
    lines = b.k("logs", "-n", "falco", "-l", "app=falco-webhook", "--tail=-1", "--since=20m").stdout
    return [json.loads(l) for l in lines.splitlines() if l.startswith('{"at"')]


def evidence(pod):
    out = b.k("get", "configmap", "-n", "falco", "-l", f"pod-name={pod}", "-o", "json").stdout
    return json.loads(out)["items"]


def cpu_and_evidence():
    name, other = f"busy5-{b.RUN}", f"calm5-{b.RUN}"
    b.apply(b.pod(name, ["sleep", "170"], cpu="250m", mem="64Mi", deadline=180))
    b.apply(b.pod(other, ["sleep", "170"], cpu="100m", deadline=180))
    b.wait_ready([name, other])
    path = cgroup(name)
    watch, starts = b.Watch(), {}
    b.sleep_until(b.next_minute() + 8)  # just after a cleanup run, so deletion is about a minute away
    before = usage(path)
    b.timed_start(name, starts, "cp /bin/dash /tmp/xmrig; exec /tmp/xmrig -c 'while :; do :; done'")
    time.sleep(5)
    limit = node(f"cat {path}/cpu.max")
    first, t1 = usage(path), time.time()
    time.sleep(20)
    second, t2 = usage(path), time.time()
    rate = (second - first) / (t2 - t1)
    last = second
    while name not in watch.gone and time.time() - t2 < 90:
        last = usage(path) or last
        time.sleep(1)
    contained = next((b.datetime.fromisoformat(e["at"]).timestamp() for e in events()
                      if e.get("pod") == name and e["event"] == "cpu"), None)
    result(limit.startswith("1000 "), f"CPU limit lowered before deletion: cpu.max is now '{limit}' (was 25000 100000)")
    result(rate <= 0.015, f"miner slowed: {rate:.3f} CPU over 20 s, against its 0.25 limit")
    result(name in watch.gone, "Kyverno then deleted the pod")
    print(f"  CPU seconds used by the miner in total: {last - before:.2f} (baseline: 0.8 to 10.7)")
    if contained and name in starts:
        print(f"  process start to CPU lowered: {1000 * (contained - starts[name]):.0f} ms")
    saved = evidence(name)
    keys = sorted(saved[0]["data"]) if saved else []
    result(keys == ["alert.json", "log-main.txt", "pod.json"], f"evidence kept after deletion: {keys}")
    spare = b.k("get", "pod", "-n", b.NS, other, "-o",
                "jsonpath={.spec.containers[0].resources.limits.cpu} {.metadata.labels.falco}").stdout.strip()
    result(spare == "100m", f"the pod beside it was not touched (limit and label: '{spare}')")
    watch.stop()
    b.clear()


def network():
    web, miner = f"web5-{b.RUN}", f"net5-{b.RUN}"
    b.apply(b.pod(web, ["nginx", "-g", "daemon off;"], cpu="100m", image="nginx:stable-alpine"))
    b.apply(b.pod(miner, ["sleep", "170"], cpu="100m", deadline=180))
    b.wait_ready([web, miner])
    ip = b.k("get", "pod", "-n", b.NS, web, "-o", "jsonpath={.status.podIP}").stdout.strip()
    b.sleep_until(b.next_minute() + 8)
    script = f"""
connect() {{ timeout 8 bash -c 'exec 3<>/dev/tcp/{ip}/80' 2>/dev/null && echo open || echo blocked; }}
echo before=$(connect)
exec 3<>/dev/tcp/{ip}/80
cp /bin/sleep /tmp/xmrig; /tmp/xmrig 100 >/dev/null 2>&1 &
sleep 8
echo after=$(connect)
printf 'GET / HTTP/1.1\\r\\nHost: web\\r\\n\\r\\n' >&3
reply=$(timeout 8 head -n 1 <&3 | tr -d '\\r')
echo "held=${{reply:-no reply}}"
"""
    out = b.k("exec", "-n", b.NS, miner, "--", "bash", "-c", script, check=False).stdout
    seen = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    result(seen.get("before") == "open" and seen.get("after") == "blocked",
           f"new connections: {seen.get('before')} before detection, {seen.get('after')} after")
    print(f"  a connection already open before detection got: {seen.get('held')}")
    b.clear()


def deployments():
    b.apply({"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": b.OUTSIDE}})
    watch = b.Watch()
    names = {b.NS: f"in5-{b.RUN}", b.OUTSIDE: f"out5-{b.RUN}"}
    for ns, name in names.items():
        spec = b.pod(name, ["sh", "-c", "cp /bin/sleep /tmp/xmrig && exec /tmp/xmrig 250"])["spec"]
        del spec["activeDeadlineSeconds"], spec["restartPolicy"]
        b.apply({"apiVersion": "apps/v1", "kind": "Deployment",
                 "metadata": {"name": name, "namespace": ns, "labels": {"experiment": "baseline"}},
                 "spec": {"replicas": 1, "selector": {"matchLabels": {"app": name}},
                          "template": {"metadata": {"labels": {"experiment": "baseline", "app": name}},
                                       "spec": spec}}})
    time.sleep(90)

    def replicas(ns):
        return b.k("get", "deploy", "-n", ns, names[ns], "-o", "jsonpath={.spec.replicas}").stdout.strip()

    def pods(ns):
        return [n for n in watch.seen if n.startswith(names[ns] + "-")]

    result(replicas(b.NS) == "0" and len(pods(b.NS)) == 1 and pods(b.NS)[0] in watch.gone,
           f"opted-in namespace: replicas {replicas(b.NS)}, {len(pods(b.NS))} pod ever created, over 90 s")
    result(bool(evidence(pods(b.NS)[0])) if pods(b.NS) else False, "its evidence was saved before it was stopped")
    result(replicas(b.OUTSIDE) == "1", f"namespace that did not opt in: replicas still {replicas(b.OUTSIDE)}")
    limit = b.k("get", "pod", "-n", b.OUTSIDE, "-l", f"app={names[b.OUTSIDE]}", "-o",
                "jsonpath={.items[0].spec.containers[0].resources.limits.cpu}").stdout.strip()
    result(limit == "10m", f"  but its miner is still contained: CPU limit {limit}")
    watch.stop()
    b.clear()
    b.k("delete", "namespace", b.OUTSIDE, "--ignore-not-found", check=False)


if __name__ == "__main__":
    parts = [cpu_and_evidence, network, deployments]
    b.clear()
    try:
        for part in parts:
            try:
                part()
            except Exception as e:
                result(False, f"{part.__name__} broke: {type(e).__name__}: {e}")
                b.clear()
    finally:
        b.k("delete", "configmap", "-n", "falco", "-l", "miner-evidence=true", "--ignore-not-found", check=False)
    sys.exit(1 if FAILED else 0)
