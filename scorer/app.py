"""Level 2: choose one pod at a time, have the sensor watch it for 60 seconds, and score what it saw.

This service can read pods and nothing else. With ACT=true it reports mining to the webhook, which
decides what to do; otherwise it only logs."""
import hmac
import json
import logging
import os
import random
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from flask import Flask, jsonify, request

import features

RULE = "ML Mining Behaviour"
SYSTEM_NAMESPACES = {"kube-system", "kube-public", "kube-node-lease", "falco", "kyverno"}
SECONDS, NEEDED = 60, 4          # 6 windows of 10 s, at least 4 must look like mining
SWEEP = int(os.getenv("SWEEP_SECONDS", "3600"))  # every pod gets a turn about once an hour
AGAIN = 600                      # a busy pod is looked at again after 10 minutes, not at once
HIGH_CPU = ('sum by (namespace, pod) (rate(container_cpu_usage_seconds_total{container!=""}[1m])) / '
            'sum by (namespace, pod) (container_spec_cpu_quota{container!=""} / container_spec_cpu_period{container!=""}) > 0.5'
            ' or (sum by (namespace, pod) (rate(container_cpu_usage_seconds_total{container!=""}[1m])) > 0.2'
            ' unless on (namespace, pod) container_spec_cpu_quota{container!=""})')


def log(event, **details):
    at = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    print(json.dumps({"at": at, "event": event, **details}), flush=True)


class Queue:
    """Whose turn is it? Busy pods and the random sweep take turns, so that neither can starve the other."""

    def __init__(self, pods, busy, skip=(), clock=time.time):
        self.pods, self.busy, self.skip, self.clock = pods, busy, set(skip) | SYSTEM_NAMESPACES, clock
        self.seen, self.due, self.last = {}, {}, "sweep"

    def next(self, node):
        now = self.clock()
        pods = {p["uid"]: p for p in self.pods(node) if p["namespace"] not in self.skip and not p["label"]}
        self.seen = {u: t for u, t in self.seen.items() if u in pods}
        # a random time within the hour, fixed anew after each look, so nobody can predict it
        self.due = {u: self.due.get(u) or now + random.uniform(0, SWEEP) for u in pods}
        names = self.busy()
        busy = [u for u, p in pods.items() if (p["namespace"], p["name"]) in names and now - self.seen.get(u, 0) > AGAIN]
        sweep = [u for u in pods if self.due[u] <= now]
        choices = {"cpu": sorted(busy, key=lambda u: self.seen.get(u, 0)), "sweep": sorted(sweep, key=self.due.get)}
        order = ("cpu", "sweep") if self.last == "sweep" else ("sweep", "cpu")
        for reason in order:
            if choices[reason]:
                uid = choices[reason][0]
                self.last, self.seen[uid], self.due[uid] = reason, now, now + random.uniform(0.5, 1.5) * SWEEP
                return {**pods[uid], "reason": reason, "seconds": SECONDS}
        return None


def judge(windows, score, threshold):
    """Score each window. Returns (is it mining, scores, features of the most suspicious window)."""
    rows = features.run_features(windows)
    scores = [round(float(s), 3) for s in score([features.vector(r) for r in rows])]
    top = rows[scores.index(max(scores))]
    shown = ("cpu_of_limit", "user_share", "rx_per_s", "tx_per_s", "top_cpu_share", "top_calls_per_cpu_s")
    return sum(s >= threshold for s in scores) >= NEEDED, scores, {k: round(top[k], 3) for k in shown}


def create_app(queue, score, threshold, token, report=None):
    if not token:
        raise ValueError("SENSOR_TOKEN is empty")
    app, lock = Flask(__name__), threading.Lock()
    app.config["MAX_CONTENT_LENGTH"] = 20_000_000
    waiting = {}  # uid: pod handed to a sensor; only those can come back

    @app.before_request
    def check_token():
        if request.path != "/healthz" and not hmac.compare_digest(
                request.headers.get("X-Sensor-Token", "").encode(), token.encode()):
            return "", 401

    @app.get("/healthz")
    def healthz():
        return "ok"

    @app.get("/next")
    def next_pod():
        with lock:
            pod = queue.next(request.args.get("node", ""))
            if not pod:
                return "", 204
            waiting[pod["uid"]] = pod
        log("watching", namespace=pod["namespace"], pod=pod["name"], reason=pod["reason"])
        return jsonify(pod)

    @app.post("/windows/<uid>")
    def windows(uid):
        with lock:
            pod = waiting.pop(uid, None)
        if not pod:
            return "", 404
        for container in request.get_json():
            if len(container) < NEEDED:
                log("too_short", namespace=pod["namespace"], pod=pod["name"], windows=len(container))
                continue
            mining, scores, why = judge(container, score, threshold)
            log("verdict", namespace=pod["namespace"], pod=pod["name"], reason=pod["reason"], mining=mining,
                scores=scores, features=why)
            if mining and report:
                report(pod, scores, why)
                break
        return "", 204

    return app


def main():
    import numpy as np
    import onnxruntime
    from kubernetes import client, config
    config.load_incluster_config()
    core = client.CoreV1Api()
    info = json.load(open("model/model.json"))
    if info["features"] != features.NAMES:
        raise SystemExit("the model was trained with other features")
    session = onnxruntime.InferenceSession("model/model.onnx", providers=["CPUExecutionProvider"])

    def score(rows):
        return session.run(["scores"], {"windows": np.array(rows, dtype=np.float32)})[0]

    def pods(node):
        found = core.list_pod_for_all_namespaces(field_selector=f"spec.nodeName={node},status.phase=Running").items
        return [{"uid": p.metadata.uid, "name": p.metadata.name, "namespace": p.metadata.namespace,
                 "label": (p.metadata.labels or {}).get("falco")} for p in found]

    def busy():
        url = "http://prometheus.falco.svc.cluster.local:9090/api/v1/query?" + urllib.parse.urlencode({"query": HIGH_CPU})
        try:
            rows = json.load(urllib.request.urlopen(url, timeout=3))["data"]["result"]
        except OSError as e:
            log("prometheus_unreachable", error=str(e))
            return set()
        return {(r["metric"]["namespace"], r["metric"]["pod"]) for r in rows}

    def report(pod, scores, why):
        alert = {"rule": RULE, "time": datetime.now(timezone.utc).isoformat(), "scores": scores, "features": why,
                 "output_fields": {"k8s.ns.name": pod["namespace"], "k8s.pod.name": pod["name"], "pod.uid": pod["uid"]}}
        r = urllib.request.Request("http://falco-webhook.falco.svc.cluster.local:5000/falco-alert",
                                   json.dumps(alert).encode(),
                                   {"Content-Type": "application/json", "X-Falco-Token": os.environ["ML_TOKEN"]})
        try:
            log("reported", namespace=pod["namespace"], pod=pod["name"], status=urllib.request.urlopen(r, timeout=30).status)
        except OSError as e:
            log("report_failed", namespace=pod["namespace"], pod=pod["name"], error=str(e))

    logging.getLogger("werkzeug").setLevel(logging.WARNING)  # the sensor asks every 5 seconds
    act = os.getenv("ACT") == "true"
    log("started", act=act, threshold=info["threshold"])
    queue = Queue(pods, busy, os.getenv("SKIP_NAMESPACES", "").split())
    create_app(queue, score, info["threshold"], os.getenv("SENSOR_TOKEN", ""),
               report if act else None).run(host="0.0.0.0", port=5000)


if __name__ == "__main__":
    main()
