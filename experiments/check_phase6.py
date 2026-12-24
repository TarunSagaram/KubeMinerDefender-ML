#!/usr/bin/env python3
"""Phase 6 check: renamed miners are caught, weak signals only mark a suspect, and a harmless
busy pod is reported by Prometheus but left running. Stand-ins only."""
import json
import sys
import time

import baseline as b
from check_phase5 import FAILED, evidence, result

POOL_PORT = 3333  # a stand-in pool: it accepts a connection and closes it
LISTEN = ("my $s=IO::Socket::INET->new(Listen=>9,LocalPort=>3333,ReuseAddr=>1) or die;"
          "while(my $c=$s->accept){close $c}")


def state(name):
    """(falco label, CPU limit) of a pod, or None if it has been deleted."""
    out = b.k("get", "pod", "-n", b.NS, name, "-o", "json", check=False)
    if out.returncode:
        return None
    pod = json.loads(out.stdout)
    if pod["metadata"].get("deletionTimestamp"):
        return None
    return (pod["metadata"]["labels"].get("falco"),
            pod["spec"]["containers"][0]["resources"]["limits"]["cpu"])


def prometheus(path):
    out = b.k("exec", "-n", "falco", "deploy/prometheus", "--",
              "wget", "-qO-", f"http://localhost:9090/api/v1/{path}").stdout
    return json.loads(out)["data"]


def main():
    names = {key: f"{key}6-{b.RUN}" for key in ("target", "renamed", "pooled", "connect", "options", "busy")}
    b.apply(b.pod(names["target"], ["perl", "-MIO::Socket::INET", "-e", LISTEN], cpu="20m", deadline=480))
    for key in ("renamed", "pooled", "connect", "options"):
        b.apply(b.pod(names[key], ["sleep", "450"], deadline=480))
    b.apply(b.pod(names["busy"], ["sh", "-c", "while :; do :; done"], cpu="100m", deadline=480))
    b.wait_ready(list(names.values()))
    b.wait_listening(names["target"], POOL_PORT)
    ip = b.k("get", "pod", "-n", b.NS, names["target"], "-o", "jsonpath={.status.podIP}").stdout.strip()
    connect = f"timeout 5 bash -c 'exec 3<>/dev/tcp/{ip}/{POOL_PORT}' 2>/dev/null"
    watch, started = b.Watch(), time.time()

    b.inside(names["renamed"], "cp /bin/sleep /tmp/kworker && exec /tmp/kworker 400")
    b.inside(names["pooled"], f"cp /bin/bash /tmp/kworker && exec /tmp/kworker -c \"{connect}; sleep 400\"")
    b.inside(names["connect"], f"{connect}; sleep 400")
    b.inside(names["options"], "bash -c 'sleep 400' kworker --donate-level=1")

    def alerted():
        return [a for a in prometheus("alerts")["alerts"]
                if a["labels"]["alertname"] == "PodHighCpuOfItsLimit" and a["state"] == "firing"]

    b.wait_until(lambda: any(a["labels"]["pod"] == names["busy"] for a in alerted())
                 and names["pooled"] in watch.gone and names["options"] in watch.gone, 330)
    waited = time.time() - started
    b.sleep_until(started + 135)  # two cleanup runs, so a suspect has had its chance to be deleted

    for key, title in (("renamed", "renamed miner (dropped program only)"),
                       ("connect", "connection to a pool port only")):
        now = state(names[key])
        result(now == ("suspect", "10m") and names[key] not in watch.gone,
               f"{title}: marked suspect, contained and not deleted {now}")
        result(bool(evidence(names[key])), "  evidence saved")
    for key, title in (("pooled", "renamed miner that contacts a pool port (two weak signals)"),
                       ("options", "program started with mining options (strong signal)")):
        result(names[key] in watch.labelled and names[key] in watch.gone, f"{title}: deleted")

    busy = state(names["busy"])
    result(busy == (None, "100m"), f"harmless busy pod: no label, limit unchanged, still running {busy}")
    flagged = sorted(a["labels"]["pod"] for a in alerted())
    result(names["busy"] in flagged, f"  Prometheus reports it: {flagged}, within {waited:.0f} s")
    target = state(names["target"])
    result(target == (None, "20m"), f"the pod that was connected to was not touched {target}")
    watch.stop()


if __name__ == "__main__":
    b.clear()
    try:
        main()
    except Exception as e:
        result(False, f"check broke: {type(e).__name__}: {e}")
    finally:
        b.clear()
        b.k("delete", "configmap", "-n", "falco", "-l", "miner-evidence=true", "--ignore-not-found", check=False)
    sys.exit(1 if FAILED else 0)
