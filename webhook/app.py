"""Label a pod falco=miner when Falco reports the miner rule. Kyverno then deletes it."""
import hmac
import json
import os
from datetime import datetime, timezone

from flask import Flask, request
from kubernetes import client, config

MINER_RULE = "Crypto Miner XMRig Detected"
SYSTEM_NAMESPACES = {"kube-system", "kube-public", "kube-node-lease", "falco", "kyverno"}


def log(event, **details):
    at = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    print(json.dumps({"at": at, "event": event, **details}), flush=True)


def create_app(api, token):
    if not token:
        raise ValueError("WEBHOOK_TOKEN is empty: refusing to accept unauthenticated alerts")
    app = Flask(__name__)

    @app.get("/healthz")
    def healthz():
        return "ok"

    @app.post("/falco-alert")
    def receive_alert():
        sent = request.headers.get("X-Falco-Token", "")
        if not hmac.compare_digest(sent.encode(), token.encode()):
            log("refused", reason="missing or wrong token", source=request.remote_addr)
            return "", 401
        alert = request.get_json(silent=True)
        if not isinstance(alert, dict):
            return "", 400
        if alert.get("rule") != MINER_RULE:
            return "", 204  # other rules never delete anything
        fields = alert.get("output_fields") or {}
        ns, pod = fields.get("k8s.ns.name"), fields.get("k8s.pod.name")
        seen = {"namespace": ns, "pod": pod, "alert_time": alert.get("time")}
        if not ns or not pod:
            log("ignored", reason="alert has no pod name", **seen)
            return "", 204
        if ns in SYSTEM_NAMESPACES:
            log("ignored", reason="system namespace", **seen)
            return "", 204
        log("received", **seen)
        try:
            api.patch_namespaced_pod(pod, ns, {"metadata": {"labels": {"falco": "miner"}}})
        except client.ApiException as e:
            log("patch_failed", status=e.status, **seen)
            return "", 204 if e.status == 404 else 502  # 404: the pod is already gone
        log("labelled", **seen)
        return "", 204

    return app


if __name__ == "__main__":
    if os.getenv("KUBERNETES_SERVICE_HOST"):
        config.load_incluster_config()
    else:
        config.load_kube_config()
    create_app(client.CoreV1Api(), os.getenv("WEBHOOK_TOKEN", "")).run(host="0.0.0.0", port=5000)
