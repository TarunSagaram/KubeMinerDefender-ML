#!/usr/bin/env python3
"""ML step 3 check: the miners work for the fake pool, cannot leave the lab, and are capped."""
import pathlib
import sys

import baseline as b
from check_phase5 import FAILED, result

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "ml"))
import record as r  # noqa: E402

REACH = ("import socket,sys\ntry:\n socket.create_connection((sys.argv[1],int(sys.argv[2])),4); print('open')\n"
         "except OSError: print('blocked')")

try:
    pool_ip = r.pod("pool", r.WORK, None, ["pool"], 50, "64Mi", role="pool")
    r.pod("try-miner", r.WORK, None, ["miner", f"host={pool_ip}", "threads=1"], 250, role="target")

    def reach(host, port):
        return r.k("exec", "-n", r.NS, "try-miner", "--", "python", "-c", REACH, host, str(port)).strip()

    result(reach(pool_ip, 443) == "open", "the miner's pod can reach the fake pool")
    api = r.k("get", "svc", "kubernetes", "-n", "default", "-o", "jsonpath={.spec.clusterIP}")
    for name, host, port in (("an internet address", "1.1.1.1", 443), ("a real pool port on the internet", "1.1.1.1", 3333),
                             ("the Kubernetes API", api, 443)):
        result(reach(host, port) == "blocked", f"it cannot reach {name}")
    b.wait_until(lambda: "share accepted" in r.k("logs", "-n", r.NS, "pool"), 150)
    shares = r.k("logs", "-n", r.NS, "pool").count("share accepted")
    result(shares > 0, f"XMRig solved {shares} made-up jobs for the fake pool")
    result(not r.k("get", "pod", "-n", r.NS, "try-miner", "-o", "jsonpath={.metadata.labels.falco}"),
           "the webhook only logs in this namespace, so the recording is not stopped")
    print(r.k("logs", "-n", r.NS, "try-miner", "--tail=6"))
finally:
    r.k("delete", "pod", "-n", r.NS, "pool", "try-miner", "--ignore-not-found", "--grace-period=0", "--force", check=False)
sys.exit(1 if FAILED else 0)
