#!/usr/bin/env python3
"""Phase 8: the baseline experiments again, on the improved system. Stand-ins only.

usage: final.py [timing] [cpu] [scenarios]     (no argument runs all three)
"""
import sys
import threading
import time

import baseline as b
from check_phase5 import cgroup, evidence, usage

b.OUT = b.ROOT / "results" / "final"


def cpu():
    """The baseline's busy stand-in and start times. CPU is read on the node, so a throttled pod
    cannot hide what it used."""
    sampler = "cp /bin/dash /tmp/xmrig; while :; do sleep 0.5; done"
    rows = []
    for offsets in ((0, 30), (15, 45)):
        names = [f"busy{o}-{b.RUN}" for o in offsets]
        for n in names:
            b.apply(b.pod(n, ["sh", "-c", sampler], cpu="250m", mem="64Mi", deadline=180))
        b.wait_ready(names)
        paths = {n: cgroup(n) for n in names}
        watch, starts, before, last, t0 = b.Watch(), {}, {}, {}, b.next_minute()
        for n, offset in zip(names, offsets):
            b.sleep_until(t0 + offset)
            before[n] = usage(paths[n])
            threading.Thread(target=b.timed_start,
                             args=(n, starts, "exec /tmp/xmrig -c 'while :; do :; done'")).start()
        end = time.time() + 130
        while time.time() < end and not all(n in watch.gone for n in names):
            for n in names:
                if n in before and n not in watch.gone:
                    last[n] = usage(paths[n]) or last.get(n)
            time.sleep(0.5)
        events = b.webhook_times()
        for n, offset in zip(names, offsets):
            used = last[n] - before[n]
            alive = b.diff(watch.gone.get(n), starts.get(n))
            rows.append({"second_of_minute": offset, "start_to_cpu_lowered_ms":
                         b.diff(events.get((n, "cpu")), starts.get(n), 1000),
                         "start_to_pod_gone_s": alive, "cpu_seconds_used": round(used, 2),
                         "average_cpus": round(used / alive, 3) if alive else ""})
        watch.stop()
        b.clear()
    rows.sort(key=lambda r: r["second_of_minute"])
    b.write_csv("cpu.csv", rows)
    for r in rows:
        print("  ", r)


def scenarios():
    """The baseline's cases, plus the two that the new rules add, watched for two cleanup cycles."""
    b.apply({"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": b.OUTSIDE}})
    keys = ("address", "renamed", "pooled", "options", "figure3", "shell", "busy", "web", "outside")
    names = {key: f"{key}-{b.RUN}" for key in keys}
    idle = ["sleep", "280"]
    # quota: 500m in all
    for key in ("address", "renamed", "pooled", "options", "figure3", "shell"):
        b.apply(b.pod(names[key], idle))
    b.apply(b.pod(names["busy"], ["sh", "-c", "while :; do :; done"], cpu="100m", deadline=180))
    b.apply(b.pod(names["web"], ["nginx", "-g", "daemon off;"], cpu="100m", image="nginx:stable-alpine"))
    b.apply(b.pod(names["outside"], idle, ns=b.OUTSIDE))
    b.wait_ready([n for key, n in names.items() if key != "outside"])
    b.wait_ready([names["outside"]], b.OUTSIDE)
    watch = b.Watch()
    deploy = f"deploy-{b.RUN}"
    spec = b.pod(deploy, ["sh", "-c", "cp /bin/sleep /tmp/xmrig && exec /tmp/xmrig 280"])["spec"]
    del spec["activeDeadlineSeconds"], spec["restartPolicy"]
    b.apply({"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {
        "name": deploy, "namespace": b.NS, "labels": {"experiment": "baseline"}},
        "spec": {"replicas": 1, "selector": {"matchLabels": {"app": deploy}},
                 "template": {"metadata": {"labels": {"experiment": "baseline", "app": deploy}}, "spec": spec}}})

    b.inside(names["address"], "sh -c true stratum+tcp://pool.invalid:3333")
    b.inside(names["renamed"], "cp /bin/sleep /tmp/kworker && exec /tmp/kworker 200")
    b.inside(names["options"], "bash -c 'sleep 200' kworker --donate-level=1")
    b.inside(names["figure3"], "exec -a xmrig sleep 200")
    b.inside(names["outside"], "cp /bin/sleep /tmp/xmrig && exec /tmp/xmrig 200", b.OUTSIDE)
    b.spawn(["script", "-qec", f"{' '.join(b.KUBECTL)} -n {b.NS} exec -it {names['shell']} -- sh -c id", "/dev/null"])
    b.spawn(b.KUBECTL + ["exec", "-n", b.NS, names["web"], "--", "sh", "-c",
                         "for i in $(seq 130); do wget -qO- http://127.0.0.1/ >/dev/null; sleep 1; done"])
    pool = f"pool-{b.RUN}"
    listen = ("my $s=IO::Socket::INET->new(Listen=>9,LocalPort=>3333,ReuseAddr=>1) or die;"
              "while(my $c=$s->accept){close $c}")
    b.apply(b.pod(pool, ["perl", "-MIO::Socket::INET", "-e", listen], cpu="20m"))
    b.wait_ready([pool])
    b.wait_listening(pool, 3333)
    ip = b.k("get", "pod", "-n", b.NS, pool, "-o", "jsonpath={.status.podIP}").stdout.strip()
    b.inside(names["pooled"], f"cp /bin/bash /tmp/kworker && exec /tmp/kworker -c 'exec 3<>/dev/tcp/{ip}/3333; sleep 200'")
    time.sleep(140)

    cases = [("miner found by pool address", "address", "miner", True),
             ("renamed miner", "renamed", "suspect", False),
             ("renamed miner that contacts a pool port", "pooled", "miner", True),
             ("program started with mining options", "options", "miner", True),
             ("paper Figure 3: exec -a xmrig sleep", "figure3", "", False),
             ("shell opened in a normal pod", "shell", "", False),
             ("harmless busy pod", "busy", "", False),
             ("web server under light load", "web", "", False),
             ("miner in another namespace", "outside", "miner", False)]
    rows = []
    for title, key, level, deleted in cases:
        n = names[key]
        seen = (watch.level.get(n, ""), n in watch.gone)
        rows.append({"case": title, "label": seen[0] or "none", "deleted": b.yes(seen[1]),
                     "evidence_saved": b.yes(evidence(n)), "as_expected": b.yes(seen == (level, deleted)), "note": ""})
    created = [n for n in watch.seen if n.startswith(deploy + "-")]
    gone = [n for n in created if n in watch.gone]
    replicas = b.k("get", "deploy", "-n", b.NS, deploy, "-o", "jsonpath={.spec.replicas}").stdout.strip()
    rows.append({"case": "miner run by a Deployment", "label": "miner", "deleted": b.yes(gone),
                 "evidence_saved": b.yes(any(evidence(n) for n in created)),
                 "as_expected": b.yes(len(created) == 1 and gone and replicas == "0"),
                 "note": f"{len(created)} pod created, {len(gone)} deleted, replicas {replicas}, in about 140 s"})
    watch.stop()
    b.clear()
    b.write_csv("scenarios.csv", rows)
    for r in rows:
        print("  ", " | ".join(str(v) for v in r.values()))


if __name__ == "__main__":
    b.OUT.mkdir(parents=True, exist_ok=True)
    parts = {"timing": b.timing, "cpu": cpu, "scenarios": scenarios}
    failed = []
    b.clear()
    for part in sys.argv[1:] or parts:
        print(f"== {part}", flush=True)
        try:
            parts[part]()
        except Exception as e:  # keep the other experiments if one breaks
            failed.append(part)
            print(f"  {part} FAILED: {type(e).__name__}: {e}", flush=True)
            b.clear()
    b.k("delete", "namespace", b.OUTSIDE, "--ignore-not-found", check=False)
    b.k("delete", "configmap", "-n", "falco", "-l", "miner-evidence=true", "--ignore-not-found", check=False)
    sys.exit(f"failed: {failed}" if failed else 0)
