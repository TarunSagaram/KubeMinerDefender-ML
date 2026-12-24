"""Act on Falco's mining alerts: slow the pod, cut its network, keep evidence and label it.

A strong signal labels the pod falco=miner, which Kyverno deletes, and stops the Deployment that
owns it where the namespace allows that. A single weak signal labels it falco=suspect: contained,
never deleted. A second, different kind of Falco signal turns a suspect into a miner.

The level 2 model has its own token, which is good for one thing: its verdict. That verdict can make
a pod a suspect. It never makes one a miner, not even as the second signal."""
import collections
import hmac
import json
import os
import threading
from datetime import datetime, timezone

from flask import Flask, request
from kubernetes import client, config

STRONG_RULES = {"Crypto Miner XMRig Detected", "Crypto Miner Options Detected"}
WEAK_RULES = {"Drop and execute new binary in container", "Connection to Mining Pool Port"}
ML_RULE = "ML Mining Behaviour"
SIGNAL = "miner-response/first-signal"  # pod annotation: which weak rule made it a suspect
SYSTEM_NAMESPACES = {"kube-system", "kube-public", "kube-node-lease", "falco", "kyverno"}
CONTAINED_CPU = "10m"  # the smallest limit the kernel enforces
CONTAINED_REQUEST = "5m"
SCALE_OPT_IN = "miner-response/scale-owner"  # namespace label, off unless set to "true"
EVIDENCE_NAMESPACE = "falco"
BLOCK_POLICY = "quarantine-flagged-pods"


def log(event, **details):
    at = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    print(json.dumps({"at": at, "event": event, **details}), flush=True)


class Responder:
    def __init__(self, core, apps, net):
        self.core, self.apps, self.net = core, apps, net
        # one alert at a time per pod, so a late weak alert cannot overwrite falco=miner
        self.locks = collections.defaultdict(threading.Lock)
        self.contained = set()  # UIDs of pods this process contained; a pod's own label proves nothing

    def limit_cpu(self, pod):
        """Lower every container's CPU in place. Kubernetes never lets a pod change its QoS class."""
        qos = pod.status.qos_class
        if qos == "BestEffort":
            return "skipped: the pod has no resources set, so none can be added"
        # Guaranteed needs request == limit; anything else must keep them different
        request_cpu = CONTAINED_CPU if qos == "Guaranteed" else CONTAINED_REQUEST
        containers = [{"name": c.name, "resources": {"limits": {"cpu": CONTAINED_CPU},
                                                     "requests": {"cpu": request_cpu}}}
                      for c in pod.spec.containers]
        self.core.patch_namespaced_pod_resize(pod.metadata.name, pod.metadata.namespace,
                                              {"spec": {"containers": containers}})
        return f"limited to {CONTAINED_CPU}"

    def block_network(self, ns):
        """Deny all traffic to and from miner and suspect pods in this namespace."""
        policy = {"apiVersion": "networking.k8s.io/v1", "kind": "NetworkPolicy",
                  "metadata": {"name": BLOCK_POLICY},
                  "spec": {"podSelector": {"matchExpressions": [
                      {"key": "falco", "operator": "In", "values": ["miner", "suspect"]}]},
                           "policyTypes": ["Ingress", "Egress"]}}
        try:
            self.net.create_namespaced_network_policy(ns, policy)
        except client.ApiException as e:
            if e.status != 409:  # 409: already there
                raise
        return "blocked once labelled"

    def save_evidence(self, alert, pod):
        ns, name = pod.metadata.namespace, pod.metadata.name
        data = {"alert.json": json.dumps(alert, indent=2),
                "pod.json": json.dumps(client.ApiClient().sanitize_for_serialization(pod), indent=2)}
        for c in pod.spec.containers:
            try:
                data[f"log-{c.name}.txt"] = self.core.read_namespaced_pod_log(
                    name, ns, container=c.name, tail_lines=200, limit_bytes=100_000) or ""
            except client.ApiException as e:
                data[f"log-{c.name}.txt"] = f"log not available: {e.status}"
        saved = self.core.create_namespaced_config_map(EVIDENCE_NAMESPACE, {
            "metadata": {"generateName": f"evidence-{name[:40]}-",
                         "labels": {"miner-evidence": "true", "pod-namespace": ns, "pod-name": name[:63]}},
            "data": data})
        return saved.metadata.name

    def stop_owner(self, pod):
        ns = pod.metadata.namespace
        replica_set = next((o for o in pod.metadata.owner_references or [] if o.kind == "ReplicaSet"), None)
        if not replica_set:
            return None
        owners = self.apps.read_namespaced_replica_set(replica_set.name, ns).metadata.owner_references or []
        deployment = next((o for o in owners if o.kind == "Deployment"), None)
        if not deployment:
            return None
        if (self.core.read_namespace(ns).metadata.labels or {}).get(SCALE_OPT_IN) != "true":
            return f"left running: namespace has not opted in ({deployment.name})"
        self.apps.patch_namespaced_deployment_scale(deployment.name, ns, {"spec": {"replicas": 0}})
        return f"scaled Deployment {deployment.name} to 0"

    def respond(self, alert, ns, name, seen):
        with self.locks[(ns, name)]:
            return self._respond(alert, ns, name, seen)

    def _respond(self, alert, ns, name, seen):
        """Returns the HTTP status. A failed step is logged and the others still run."""
        try:
            pod = self.core.read_namespaced_pod(name, ns)
        except client.ApiException as e:
            log("patch_failed", status=e.status, **seen)
            return 204 if e.status == 404 else 502  # 404: the pod is already gone
        current = (pod.metadata.labels or {}).get("falco")
        strong = alert["rule"] in STRONG_RULES
        first = (pod.metadata.annotations or {}).get(SIGNAL)
        model = alert["rule"] == ML_RULE
        watched = (alert.get("output_fields") or {}).get("pod.uid")
        if model and watched != pod.metadata.uid:
            log("ignored", reason="the pod the model watched has been replaced", **seen)
            return 204
        known = pod.metadata.uid in self.contained
        if known and (current == "miner" or (current == "suspect" and not strong and (model or alert["rule"] == first))):
            log("already_contained", level=current, **seen)
            return 204

        def step(event, action, *args):
            try:
                result = action(*args)
            except Exception as e:  # keep going: a later step may still work
                log(event, error=f"{type(e).__name__} {getattr(e, 'status', '')}".strip(), **seen)
            else:
                if result:
                    log(event, result=result, **seen)

        # A label can come from the pod's author, so it may raise the level but never skip containment.
        # After a webhook restart this contains a pod a second time, which is harmless.
        if not known or not current:  # no label: someone released it since
            step("cpu", self.limit_cpu, pod)
            step("network", self.block_network, ns)
            step("evidence", self.save_evidence, alert, pod)  # before anything can delete the pod
            self.contained.add(pod.metadata.uid)
        second = current == "suspect" and not model and first != ML_RULE and alert["rule"] != first
        level = "miner" if strong or current == "miner" or second else "suspect"
        metadata = {"labels": {"falco": level}}
        if level == "suspect":
            # a Falco signal replaces the model's, so that a second Falco signal still counts as the second
            metadata["annotations"] = {SIGNAL: first if model and current and first else alert["rule"]}
        status = 204
        try:
            self.core.patch_namespaced_pod(name, ns, {"metadata": metadata})
            log("labelled", level=level, **seen)
        except client.ApiException as e:
            log("patch_failed", status=e.status, **seen)
            status = 204 if e.status == 404 else 502
        if level == "miner":
            step("owner", self.stop_owner, pod)
        return status


def create_app(core, apps, net, token, observe_only=(), ml_token=""):
    if not token:
        raise ValueError("WEBHOOK_TOKEN is empty: refusing to accept unauthenticated alerts")
    app = Flask(__name__)
    responder = Responder(core, apps, net)

    @app.get("/healthz")
    def healthz():
        return "ok"

    @app.post("/falco-alert")
    def receive_alert():
        sent = request.headers.get("X-Falco-Token", "")
        from_falco = hmac.compare_digest(sent.encode(), token.encode())
        from_model = bool(ml_token) and hmac.compare_digest(sent.encode(), ml_token.encode())
        if not from_falco and not from_model:
            log("refused", reason="missing or wrong token", source=request.remote_addr)
            return "", 401
        alert = request.get_json(silent=True)
        if not isinstance(alert, dict):
            return "", 400
        rule = alert.get("rule")
        if from_model != (rule == ML_RULE):
            log("refused", reason="this token may not send this rule", rule=rule, source=request.remote_addr)
            return "", 403
        if rule not in STRONG_RULES | WEAK_RULES | {ML_RULE}:
            return "", 204  # other rules never act on a pod
        fields = alert.get("output_fields") or {}
        ns, pod = fields.get("k8s.ns.name"), fields.get("k8s.pod.name")
        seen = {"namespace": ns, "pod": pod, "rule": rule, "alert_time": alert.get("time")}
        if not ns or not pod:
            log("ignored", reason="alert has no pod name", **seen)
            return "", 204
        if ns in SYSTEM_NAMESPACES:
            log("ignored", reason="system namespace", **seen)
            return "", 204
        if ns in observe_only:
            log("observed", **seen)
            return "", 204
        log("received", **seen)
        return "", responder.respond(alert, ns, pod, seen)

    return app


if __name__ == "__main__":
    if os.getenv("KUBERNETES_SERVICE_HOST"):
        config.load_incluster_config()
    else:
        config.load_kube_config()
    create_app(client.CoreV1Api(), client.AppsV1Api(), client.NetworkingV1Api(),
               os.getenv("WEBHOOK_TOKEN", ""),
               set(os.getenv("OBSERVE_ONLY_NAMESPACES", "").split()),
               os.getenv("ML_TOKEN", "")).run(host="0.0.0.0", port=5000)
