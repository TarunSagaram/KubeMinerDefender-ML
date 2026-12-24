#!/usr/bin/env python3
"""Phase 7 check: prevention reports first, then refuses in miner-lab, and leaves the rest alone.
Run after scripts/14-install-prevention.sh. No unapproved image is ever downloaded."""
import json
import sys
import time

import baseline as b
from check_phase5 import FAILED, result

TEST, OPEN = "prevent-test", "prevent-open"
UNAPPROVED = "registry.invalid/tools/miner:1"  # cannot resolve, so it can never be pulled


def manifest(name, ns, image=b.IMAGE, limit=True):
    obj = b.pod(name, ["sleep", "200"], ns=ns, image=image, deadline=600)
    if not limit:
        del obj["spec"]["containers"][0]["resources"]
    return json.dumps(obj)


def would_create(ns, **changes):
    """Ask the API server, with all admission checks, without creating anything."""
    r = b.k("create", "--dry-run=server", "-f", "-", stdin=manifest(f"dry7-{b.RUN}", ns, **changes), check=False)
    return r.returncode == 0, r.stderr.strip()


def expect(title, ns, allowed, **changes):
    ok, why = would_create(ns, **changes)
    policy = next((p for p in ("enforce-cpu-limits", "enforce-approved-images") if p in why), "")
    result(ok == allowed, f"{title}: {'accepted' if ok else 'refused ' + policy}".rstrip()
           + ("" if ok or policy else f" ({why[:200]})"))


def reports(ns):
    """{(pod, policy): pass or fail} from Kyverno's policy reports."""
    out = json.loads(b.k("get", "policyreport", "-n", ns, "-o", "json").stdout)["items"]
    return {((r.get("scope") or {}).get("name"), x["policy"]): x["result"] for r in out for x in r.get("results", [])}


def ready(*names):
    for name in names:
        b.k("wait", "--for=jsonpath={.status.conditionStatus.ready}=true", "--timeout=120s",
            f"validatingpolicy.policies.kyverno.io/{name}")


def audit():
    print("--- report only")
    b.k("delete", "validatingpolicy.policies.kyverno.io", "enforce-cpu-limits", "enforce-approved-images",
        "--ignore-not-found")
    ready("audit-cpu-limits", "audit-approved-images")
    time.sleep(5)
    cases = {"nolimit": dict(limit=False), "badimage": dict(image=UNAPPROVED), "good": {}}
    for name, changes in cases.items():
        made = b.k("apply", "-f", "-", stdin=manifest(name, TEST, **changes), check=False).returncode == 0
        result(made, f"pod '{name}' was still created")
    wanted = {("nolimit", "audit-cpu-limits"): "fail", ("nolimit", "audit-approved-images"): "pass",
              ("badimage", "audit-cpu-limits"): "pass", ("badimage", "audit-approved-images"): "fail",
              ("good", "audit-cpu-limits"): "pass", ("good", "audit-approved-images"): "pass"}
    b.wait_until(lambda: set(wanted) <= set(reports(TEST)), 180)
    got = reports(TEST)
    for key, value in wanted.items():
        result(got.get(key) == value, f"report for '{key[0]}', {key[1]}: {got.get(key)}")
    all_reports = json.loads(b.k("get", "policyreport", "-A", "-o", "json").stdout)["items"]
    system = [r["metadata"]["namespace"] for r in all_reports
              if r["metadata"]["namespace"] in ("kube-system", "falco", "kyverno")
              and any(x["policy"].startswith("audit-") for x in r.get("results", []))]
    result(not system, f"no reports about system pods ({len(system)})")


def enforce():
    print("--- blocking in miner-lab")
    b.k("apply", "-f", str(b.ROOT / "k8s" / "prevention-enforce.yaml"))
    ready("enforce-cpu-limits", "enforce-approved-images")
    b.wait_until(lambda: not would_create(b.NS, image=UNAPPROVED)[0], 60)
    expect("miner-lab, unapproved image", b.NS, False, image=UNAPPROVED)
    expect("miner-lab, a public miner image", b.NS, False, image="someone/xmrig:latest")
    expect("miner-lab, official image", b.NS, True)
    expect("miner-lab, no CPU limit (the namespace default fills it in)", b.NS, True, limit=False)
    expect("unlabelled namespace, unapproved image", OPEN, True, image=UNAPPROVED)
    expect("kube-system, unapproved image", "kube-system", True, image=UNAPPROVED, limit=False)

    b.k("label", "namespace", TEST, "miner-response/prevention=enforce", "--overwrite")
    time.sleep(5)
    expect("enforced namespace without defaults, no CPU limit", TEST, False, limit=False)
    expect("enforced namespace without defaults, limit and official image", TEST, True)
    swap = b.k("set", "image", "-n", TEST, "pod/good", f"main={UNAPPROVED}", "--dry-run=server", check=False)
    result(swap.returncode != 0 and "enforce-approved-images" in swap.stderr,
           "changing a running pod's image to an unapproved one: refused")
    for name in ("nolimit", "badimage"):
        r = b.k("label", "pod", "-n", TEST, name, "falco=suspect", check=False)
        result(r.returncode == 0, f"the response can still label the older pod '{name}'")

    print("--- system pods")
    for ns, name in (("kube-system", "coredns"), ("falco", "falco-falcosidekick")):
        b.k("rollout", "restart", f"deploy/{name}", "-n", ns)
        done = b.k("rollout", "status", f"deploy/{name}", "-n", ns, "--timeout=180s", check=False)
        result(done.returncode == 0, f"{ns}/{name} restarts normally")


if __name__ == "__main__":
    b.clear()
    try:
        for ns in (TEST, OPEN):
            b.apply({"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": ns}})
        time.sleep(3)
        audit()
        enforce()
    except Exception as e:
        result(False, f"check broke: {type(e).__name__}: {e}")
    finally:
        b.k("delete", "namespace", TEST, OPEN, "--ignore-not-found", check=False)
    sys.exit(1 if FAILED else 0)
