#!/usr/bin/env python3
"""ML step 1 check: a pod cannot use the response's own label to hide from it.
Run after scripts/06-deploy-webhook.sh and scripts/14-install-prevention.sh. The stand-in is sleep."""
import json
import sys
import time

import baseline as b
from check_phase5 import FAILED, evidence, events, result

NS = "label-test"  # outside miner-lab, so nothing deletes the pod
AUTHOR = ["--as=dev", "--as-group=system:authenticated"]
POLICY = "validatingpolicy.policies.kyverno.io/protect-response-labels"


def manifest(name, labels=None):
    obj = b.pod(name, ["sleep", "200"], ns=NS)
    obj["metadata"]["labels"].update(labels or {})
    return json.dumps(obj)


def as_author(*args, stdin=None):
    r = b.k(*args, *AUTHOR, stdin=stdin, check=False)
    return r.returncode == 0, r.stderr.strip()


def refused(outcome, text):
    ok, why = outcome
    result(not ok and "protect-response-labels" in why, text + ("" if not ok else ": was accepted") +
           ("" if ok or "protect-response-labels" in why else f" ({why[:200]})"))


def policy_checks():
    b.k("wait", "--for=jsonpath={.status.conditionStatus.ready}=true", "--timeout=120s", POLICY)
    b.k("create", "rolebinding", "dev", "--clusterrole=edit", "--user=dev", "-n", NS)
    b.wait_until(lambda: not as_author("create", "--dry-run=server", "-f", "-",
                                       stdin=manifest("probe", {"falco": "miner"}))[0], 60)
    for level in ("miner", "suspect"):
        refused(as_author("create", "-f", "-", stdin=manifest("forged", {"falco": level})),
                f"author cannot create a pod labelled falco={level}")
    result(as_author("create", "-f", "-", stdin=manifest("plain"))[0], "author can create an ordinary pod")
    result(as_author("label", "pod", "plain", "-n", NS, "team=blue")[0], "author can add another label")
    refused(as_author("label", "pod", "plain", "-n", NS, "falco=miner"), "author cannot add the falco label")
    b.k("label", "pod", "plain", "-n", NS, "falco=suspect")
    refused(as_author("label", "pod", "plain", "-n", NS, "falco-"), "author cannot remove the falco label")
    refused(as_author("annotate", "pod", "plain", "-n", NS, "miner-response/first-signal=x"),
            "author cannot set the first-signal annotation")


def forged_pod_is_contained():
    b.k("delete", POLICY)
    time.sleep(5)
    b.wait_until(lambda: as_author("create", "--dry-run=server", "-f", "-",
                                   stdin=manifest("probe", {"falco": "miner"}))[0], 60)
    ok, why = as_author("create", "-f", "-", stdin=manifest("forged", {"falco": "miner"}))
    result(ok, "with the policy removed, the forged pod is created" + ("" if ok else f" ({why[:200]})"))
    b.wait_ready(["forged"], ns=NS)
    b.inside("forged", "cp /bin/sleep /tmp/xmrig; exec /tmp/xmrig 100", ns=NS)
    b.wait_until(lambda: any(e.get("pod") == "forged" and e["event"] == "labelled" for e in events()), 40)
    limit = b.k("get", "pod", "forged", "-n", NS, "-o",
                "jsonpath={.spec.containers[0].resources.limits.cpu}").stdout
    result(limit == "10m", f"the forged pod was still contained: CPU limit {limit}")
    blocked = b.k("get", "networkpolicy", "quarantine-flagged-pods", "-n", NS, check=False).returncode == 0
    result(blocked and bool(evidence("forged")), "its network was blocked and evidence was kept")


if __name__ == "__main__":
    b.k("delete", "namespace", NS, "--ignore-not-found")
    try:
        b.apply({"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": NS}})
        time.sleep(3)
        policy_checks()
        forged_pod_is_contained()
    except Exception as e:
        result(False, f"check broke: {type(e).__name__}: {e}")
    finally:
        b.k("apply", "-f", str(b.ROOT / "k8s" / "protect-labels.yaml"), check=False)
        b.k("delete", "namespace", NS, "--ignore-not-found", check=False)
        b.k("delete", "configmap", "-n", "falco", "-l", "pod-name=forged", "--ignore-not-found", check=False)
    sys.exit(1 if FAILED else 0)
