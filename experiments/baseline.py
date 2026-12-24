#!/usr/bin/env python3
"""Baseline experiments. Every stand-in is harmless (sleep, true or an empty loop) and CPU-capped.

usage: baseline.py [timing] [cpu] [scenarios] [paper]     (no argument runs all four)
"""
import csv
import json
import pathlib
import statistics
import subprocess
import sys
import threading
import time
from datetime import datetime

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "results" / "baseline"
KUBECTL = ["kubectl", "--context", "cryptojack"]
NS, OUTSIDE = "miner-lab", "miner-outside"
MINER = "Crypto Miner XMRig Detected"
IMAGE = "debian:bookworm-slim"
RUN = format(int(time.time()) % 46656, "x")  # keeps pod names unique between runs
PROCS = []


def k(*args, stdin=None, check=True):
    r = subprocess.run(KUBECTL + list(args), input=stdin, capture_output=True, text=True, timeout=300)
    if check and r.returncode:
        raise RuntimeError(f"kubectl {' '.join(args)}: {r.stderr.strip()}")
    return r


def apply(obj):
    k("apply", "-f", "-", stdin=json.dumps(obj))


def pod(name, command, cpu="20m", mem="32Mi", ns=NS, image=IMAGE, deadline=300, **container):
    return {"apiVersion": "v1", "kind": "Pod",
            "metadata": {"name": name, "namespace": ns, "labels": {"experiment": "baseline"}},
            "spec": {"activeDeadlineSeconds": deadline, "restartPolicy": "Never",
                     "terminationGracePeriodSeconds": 1,
                     "containers": [{"name": "main", "image": image, "command": command,
                                     "resources": {"limits": {"cpu": cpu, "memory": mem}}, **container}]}}


def wait_ready(names, ns=NS):
    k("wait", "-n", ns, "--for=condition=Ready", *[f"pod/{n}" for n in names], "--timeout=240s")


def wait_listening(name, port):
    """A container is Ready before its program listens, which takes seconds under a small CPU limit."""
    socket = f":{port:04X} 00000000:0000 0A"  # 0A is LISTEN
    wait_until(lambda: k("exec", "-n", NS, name, "--", "grep", "-q", socket, "/proc/net/tcp",
                         check=False).returncode == 0, 90)


def clear():
    for p in PROCS:
        p.kill()
    PROCS.clear()
    for ns in (NS, OUTSIDE):
        k("delete", "deploy,pod", "-n", ns, "-l", "experiment=baseline", "--grace-period=1",
          "--ignore-not-found", "--wait=true", check=False)


def spawn(args):
    p = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, text=True)
    PROCS.append(p)
    return p


def inside(name, script, ns=NS):
    return spawn(KUBECTL + ["exec", "-n", ns, name, "--", "bash", "-c", script])


def timed_start(name, starts, command):
    # the pod writes the time itself, with a shell builtin, just before starting the stand-in
    line = inside(name, "echo $EPOCHREALTIME; " + command).stdout.readline().strip()
    if line:
        starts[name] = float(line)


class Watch:
    """Records when each experiment pod is labelled, marked for deletion and gone."""

    def __init__(self):
        fields = ("{.type}|{.object.metadata.name}|{.object.metadata.deletionTimestamp}"
                  "|{.object.metadata.labels.falco}{'\\n'}")
        self.seen, self.labelled, self.deleting, self.gone = {}, {}, {}, {}
        self.level = {}  # last falco label seen on each pod
        self.proc = subprocess.Popen(
            KUBECTL + ["get", "pods", "-A", "-l", "experiment=baseline", "--watch",
                       "--output-watch-events", "-o", "jsonpath=" + fields],
            stdout=subprocess.PIPE, text=True)
        threading.Thread(target=self._read, daemon=True).start()
        time.sleep(2)

    def _read(self):
        for line in self.proc.stdout:
            now, parts = time.time(), line.rstrip("\n").split("|")
            if len(parts) != 4:
                continue
            kind, name, deleting, label = parts
            self.seen.setdefault(name, now)
            if label:
                self.level[name] = label
            if label == "miner":
                self.labelled.setdefault(name, now)
            if deleting:
                self.deleting.setdefault(name, now)
            if kind == "DELETED":
                self.gone[name] = now

    def stop(self):
        self.proc.kill()


def wait_until(done, timeout):
    end = time.time() + timeout
    while time.time() < end and not done():
        time.sleep(1)


def sleep_until(at):
    time.sleep(max(0.0, at - time.time()))


def next_minute():
    return (int((time.time() + 3) // 60) + 1) * 60


def webhook_times():
    times = {}
    for line in k("logs", "-n", "falco", "-l", "app=falco-webhook", "--tail=-1", "--since=20m").stdout.splitlines():
        if line.startswith('{"at"'):
            r = json.loads(line)
            if r.get("pod"):
                times.setdefault((r["pod"], r["event"]), datetime.fromisoformat(r["at"]).timestamp())
    return times


def falco_alerts(rule):
    log = k("logs", "-n", "falco", "ds/falco", "-c", "falco", "--since=20m").stdout
    found = {}
    for line in log.splitlines():
        if line.startswith("{") and f'"rule":"{rule}"' in line:
            alert = json.loads(line)
            found[alert["output_fields"].get("k8s.pod.name")] = alert
    return found


def write_csv(name, rows):
    with open(OUT / name, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def diff(a, b, scale=1.0, digits=1):
    return "" if a is None or b is None else round((a - b) * scale, digits)


def timing():
    """20 miners, started every 3 s across the cleanup minute (two batches of 10, for the quota)."""
    rows = []
    for batch, offset in enumerate((0, 3)):
        names = [f"t{batch}{i}-{RUN}" for i in range(10)]
        for n in names:
            apply(pod(n, ["sh", "-c", "cp /bin/sleep /tmp/xmrig && exec sleep 280"], cpu="50m"))
        wait_ready(names)
        watch, starts, threads, t0 = Watch(), {}, [], next_minute()
        for i, n in enumerate(names):
            sleep_until(t0 + offset + 6 * i)
            threads.append(threading.Thread(target=timed_start, args=(n, starts, "exec /tmp/xmrig 200")))
            threads[-1].start()
        wait_until(lambda: all(n in watch.gone for n in names), 130)
        events = webhook_times()
        for i, n in enumerate(names):
            start, got = starts.get(n), events.get((n, "received"))
            rows.append({"trial": batch * 10 + i + 1, "second_of_minute": offset + 6 * i,
                         "start_to_webhook_ms": diff(got, start, 1000),
                         "webhook_to_label_ms": diff(events.get((n, "labelled")), got, 1000),
                         "start_to_delete_request_s": diff(watch.deleting.get(n), start),
                         "start_to_pod_gone_s": diff(watch.gone.get(n), start),
                         "start_to_cpu_lowered_ms": diff(events.get((n, "cpu")), start, 1000)})
        watch.stop()
        clear()
        print(f"timing batch {batch + 1} of 2 done", flush=True)
    rows.sort(key=lambda r: r["second_of_minute"])
    write_csv("timing.csv", rows)
    for column in list(rows[0])[2:]:
        values = [r[column] for r in rows if r[column] != ""]
        if values:
            print(f"  {column}: median {statistics.median(values)}, min {min(values)}, "
                  f"max {max(values)}, measured {len(values)} of {len(rows)}")
        else:
            print(f"  {column}: nothing measured")


def cpu():
    """CPU a busy miner stand-in gets through before it is removed (limit 0.25 CPU)."""
    sampler = ("cp /bin/dash /tmp/xmrig; while :; do "
               "awk '/^usage_usec/{print $2}' /sys/fs/cgroup/cpu.stat; sleep 0.5; done")
    rows = []
    for offsets in ((0, 30), (15, 45)):
        names = [f"busy{o}-{RUN}" for o in offsets]
        for n in names:
            apply(pod(n, ["sh", "-c", sampler], cpu="250m", mem="64Mi", deadline=180))
        wait_ready(names)
        latest = {}

        def follow(name, stream):
            for line in stream:
                if line.strip().isdigit():
                    latest[name] = int(line)

        for n in names:
            stream = spawn(KUBECTL + ["logs", "-f", "-n", NS, n]).stdout
            threading.Thread(target=follow, args=(n, stream), daemon=True).start()
        watch, starts, before, t0 = Watch(), {}, {}, next_minute()
        for n, offset in zip(names, offsets):
            sleep_until(t0 + offset)
            before[n] = latest.get(n, 0)
            threading.Thread(target=timed_start,
                             args=(n, starts, "exec /tmp/xmrig -c 'while :; do :; done'")).start()
        wait_until(lambda: all(n in watch.gone for n in names), 130)
        time.sleep(2)
        for n, offset in zip(names, offsets):
            used = (latest.get(n, 0) - before[n]) / 1e6
            alive = diff(watch.gone.get(n), starts.get(n))
            rows.append({"second_of_minute": offset, "start_to_pod_gone_s": alive,
                         "cpu_seconds_used": round(used, 1),
                         "average_cpus": round(used / alive, 3) if alive else ""})
        watch.stop()
        clear()
    rows.sort(key=lambda r: r["second_of_minute"])
    write_csv("cpu.csv", rows)
    for r in rows:
        print("  ", r)


def yes(value):
    return "yes" if value else "no"


def scenarios():
    """One of each case, side by side, watched for two cleanup cycles."""
    apply({"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": OUTSIDE}})
    idle = ["sleep", "280"]
    names = {key: f"{key}-{RUN}" for key in ("address", "renamed", "figure3", "shell", "busy", "web", "outside")}
    for key in ("address", "renamed", "figure3", "shell"):
        apply(pod(names[key], idle))
    apply(pod(names["busy"], ["sh", "-c", "while :; do :; done"], cpu="100m", deadline=180))
    apply(pod(names["web"], ["nginx", "-g", "daemon off;"], cpu="100m", image="nginx:stable-alpine"))
    apply(pod(names["outside"], idle, ns=OUTSIDE))
    wait_ready([n for key, n in names.items() if key != "outside"])
    wait_ready([names["outside"]], OUTSIDE)
    watch = Watch()
    deploy = f"deploy-{RUN}"
    template = pod(deploy, ["sh", "-c", "cp /bin/sleep /tmp/xmrig && exec /tmp/xmrig 280"])
    spec = template["spec"]
    del spec["activeDeadlineSeconds"], spec["restartPolicy"]  # not allowed in a Deployment
    apply({"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {
        "name": deploy, "namespace": NS, "labels": {"experiment": "baseline"}},
        "spec": {"replicas": 1, "selector": {"matchLabels": {"app": deploy}},
                 "template": {"metadata": {"labels": {"experiment": "baseline", "app": deploy}}, "spec": spec}}})

    inside(names["address"], "sh -c true stratum+tcp://pool.invalid:3333")
    inside(names["renamed"], "cp /bin/sleep /tmp/kworker && exec /tmp/kworker 200")
    inside(names["figure3"], "exec -a xmrig sleep 200")
    inside(names["outside"], "cp /bin/sleep /tmp/xmrig && exec /tmp/xmrig 200", OUTSIDE)
    spawn(["script", "-qec", f"{' '.join(KUBECTL)} -n {NS} exec -it {names['shell']} -- sh -c id", "/dev/null"])
    spawn(KUBECTL + ["exec", "-n", NS, names["web"], "--", "sh", "-c",
                     "for i in $(seq 130); do wget -qO- http://127.0.0.1/ >/dev/null; sleep 1; done"])
    time.sleep(140)

    fired = falco_alerts(MINER)
    cases = [("miner found by pool address", "address", (True, True, True)),
             ("renamed miner", "renamed", (False, False, False)),
             ("paper Figure 3: exec -a xmrig sleep", "figure3", (False, False, False)),
             ("shell opened in a normal pod", "shell", (False, False, False)),
             ("harmless busy pod", "busy", (False, False, False)),
             ("web server under light load", "web", (False, False, False)),
             ("miner in another namespace", "outside", (True, True, False))]
    rows = []
    for title, key, expected in cases:
        n = names[key]
        seen = (n in fired, n in watch.labelled, n in watch.gone)
        rows.append({"case": title, "miner_rule_fired": yes(seen[0]), "labelled": yes(seen[1]),
                     "deleted": yes(seen[2]), "as_expected": yes(seen == expected), "note": ""})
    created = [n for n in watch.seen if n.startswith(deploy + "-")]
    removed = [n for n in created if n in watch.gone]
    rows.append({"case": "miner run by a Deployment", "miner_rule_fired": yes(any(n in fired for n in created)),
                 "labelled": yes(any(n in watch.labelled for n in created)), "deleted": yes(removed),
                 "as_expected": yes(removed and len(created) > len(removed)),
                 "note": f"{len(created)} pods created, {len(removed)} deleted, in about 140 s"})
    watch.stop()
    clear()
    write_csv("scenarios.csv", rows)
    for r in rows:
        print("  ", " | ".join(str(v) for v in r.values()))


SEND = ("import sys,urllib.request as u\n"
        "try:\n"
        "    r=u.urlopen(u.Request(sys.argv[1],sys.argv[2].encode(),{'Content-Type':'application/json'}),timeout=5)\n"
        "    print(r.status)\n"
        "except Exception as e:\n"
        "    print(type(e).__name__, e)\n")


def paper():
    """How the paper's own webhook listing treats a forged alert and a shell alert (miner-lab only)."""
    source = (ROOT / "experiments" / "paper_webhook.py").read_text()
    webhook = {"name": "paper-webhook", "namespace": "falco"}
    apply({"apiVersion": "v1", "kind": "ConfigMap", "metadata": webhook, "data": {"app.py": source}})
    apply({"apiVersion": "v1", "kind": "Service", "metadata": webhook,
           "spec": {"selector": {"app": "paper-webhook"}, "ports": [{"port": 5000}]}})
    apply({"apiVersion": "v1", "kind": "Pod",
           "metadata": {**webhook, "labels": {"app": "paper-webhook"}},
           "spec": {"serviceAccountName": "falco-webhook", "terminationGracePeriodSeconds": 1,
                    "activeDeadlineSeconds": 300,
                    "containers": [{"name": "main", "image": "falco-webhook:0.1.0", "imagePullPolicy": "Never",
                                    "command": ["python", "-u", "/paper/app.py"],
                                    "resources": {"limits": {"cpu": "100m", "memory": "128Mi"}},
                                    "readinessProbe": {"tcpSocket": {"port": 5000}},
                                    "volumeMounts": [{"name": "code", "mountPath": "/paper"}]}],
                    "volumes": [{"name": "code", "configMap": {"name": "paper-webhook"}}]}})
    try:
        forged, shell, sender = f"forged-{RUN}", f"shelled-{RUN}", f"sender-{RUN}"
        apply(pod(forged, ["sleep", "280"]))
        apply(pod(shell, ["sleep", "280"]))
        apply(pod(sender, ["sleep", "280"], cpu="50m", mem="64Mi", image="falco-webhook:0.1.0",
                  imagePullPolicy="Never"))
        wait_ready([forged, shell, sender])
        wait_ready(["paper-webhook"], "falco")
        watch = Watch()

        def send(service, alert):
            return k("exec", "-n", NS, sender, "--", "python", "-c", SEND,
                     f"http://{service}.falco:5000/falco-alert", json.dumps(alert)).stdout.strip()

        def forged_alert(target):
            return {"rule": MINER, "output_fields": {"k8s.ns.name": NS, "k8s.pod.name": target}}

        ours = send("falco-webhook", forged_alert(forged))
        theirs = send("paper-webhook", forged_alert(forged))
        spawn(["script", "-qec", f"{' '.join(KUBECTL)} -n {NS} exec -it {shell} -- sh -c id", "/dev/null"])
        time.sleep(8)
        real = falco_alerts("Terminal shell in container").get(shell)
        replay = send("paper-webhook", real) if real else "no shell alert found"
        wait_until(lambda: forged in watch.gone and shell in watch.gone, 90)
        rows = [{"case": "forged alert from another pod, this webhook", "reply": ours,
                 "pod_deleted": "request blocked before reaching it"},
                {"case": "forged alert from another pod, paper's webhook", "reply": theirs,
                 "pod_deleted": yes(forged in watch.gone)},
                {"case": "real shell alert replayed to paper's webhook", "reply": replay,
                 "pod_deleted": yes(shell in watch.gone)}]
        watch.stop()
        write_csv("paper_webhook.csv", rows)
        for r in rows:
            print("  ", " | ".join(r.values()))
    finally:
        k("delete", "pod,service,configmap", "paper-webhook", "-n", "falco", "--ignore-not-found", check=False)
        clear()


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    parts = {"timing": timing, "cpu": cpu, "scenarios": scenarios, "paper": paper}
    failed = []
    clear()
    for part in sys.argv[1:] or parts:
        print(f"== {part}", flush=True)
        try:
            parts[part]()
        except Exception as e:  # keep the other experiments if one breaks
            failed.append(part)
            print(f"  {part} FAILED: {type(e).__name__}: {e}", flush=True)
            clear()
    k("delete", "namespace", OUTSIDE, "--ignore-not-found", check=False)
    sys.exit(f"failed: {failed}" if failed else 0)
