import copy
import json
import pathlib
import sys
import unittest

from kubernetes import client

sys.path.insert(0, str(pathlib.Path(__file__).parents[1]))
from app import create_app  # noqa: E402

ALERT = json.loads((pathlib.Path(__file__).parent / "fixtures" / "miner-alert.json").read_text())


DROPPED = "Drop and execute new binary in container"
POOL_PORT = "Connection to Mining Pool Port"


def meta(**kwargs):
    return client.V1ObjectMeta(**kwargs)


def owner(kind, name):
    return client.V1OwnerReference(api_version="apps/v1", kind=kind, name=name, uid="u")


class FakeCluster:
    """Stands in for the three Kubernetes APIs and records what the webhook asked for."""

    def __init__(self, qos="Burstable", labels=None, owned=False, opted_in=False, fail=(), annotations=None):
        self.calls, self.fail = [], set(fail)
        self.opted_in = opted_in
        self.pod = client.V1Pod(
            metadata=meta(name="by-name", namespace="miner-lab", uid="pod-1", labels=labels, annotations=annotations,
                          owner_references=[owner("ReplicaSet", "web-abc")] if owned else None),
            spec=client.V1PodSpec(containers=[client.V1Container(name="main")]),
            status=client.V1PodStatus(qos_class=qos))

    def record(self, call, *details):
        if call in self.fail:
            raise client.ApiException(status=500)
        self.calls.append((call, *details))

    def done(self):
        return [c[0] for c in self.calls]

    def read_namespaced_pod(self, name, ns):
        return self.pod

    def patch_namespaced_pod_resize(self, name, ns, body):
        self.record("resize", body["spec"]["containers"][0]["resources"])

    def create_namespaced_network_policy(self, ns, body):
        self.record("block", ns, body["spec"])

    def read_namespaced_pod_log(self, name, ns, **kwargs):
        return "a log line"

    def create_namespaced_config_map(self, ns, body):
        self.record("evidence", ns, body["data"])
        return client.V1ConfigMap(metadata=meta(name="evidence-by-name-x"))

    def patch_namespaced_pod(self, name, ns, body):
        self.record("label", ns, name, body["metadata"]["labels"])
        self.pod.metadata.labels = {**(self.pod.metadata.labels or {}), **body["metadata"]["labels"]}
        self.pod.metadata.annotations = {**(self.pod.metadata.annotations or {}),
                                         **body["metadata"].get("annotations", {})}

    def read_namespaced_replica_set(self, name, ns):
        return client.V1ReplicaSet(metadata=meta(name=name, owner_references=[owner("Deployment", "web")]))

    def read_namespace(self, ns):
        labels = {"miner-response/scale-owner": "true"} if self.opted_in else {}
        return client.V1Namespace(metadata=meta(name=ns, labels=labels))

    def patch_namespaced_deployment_scale(self, name, ns, body):
        self.record("scale", name, body["spec"]["replicas"])


class WebhookTest(unittest.TestCase):
    def post(self, alert, cluster=None, token="t0ken"):
        cluster = cluster or FakeCluster()
        http = create_app(cluster, cluster, cluster, "t0ken").test_client()
        headers = {"X-Falco-Token": token} if token is not None else {}
        return http.post("/falco-alert", json=alert, headers=headers).status_code, cluster

    def altered(self, **changes):
        alert = copy.deepcopy(ALERT)
        for key, value in changes.items():
            if key == "rule":
                alert["rule"] = value
            else:
                alert["output_fields"][key.replace("_", ".")] = value
        return alert

    def test_miner_is_slowed_blocked_recorded_then_labelled(self):
        status, cluster = self.post(ALERT)
        self.assertEqual(status, 204)
        self.assertEqual(cluster.done(), ["resize", "block", "evidence", "label"])
        self.assertEqual(cluster.calls[0][1], {"limits": {"cpu": "10m"}, "requests": {"cpu": "5m"}})
        self.assertEqual(cluster.calls[1][2]["policyTypes"], ["Ingress", "Egress"])
        self.assertEqual(set(cluster.calls[2][2]), {"alert.json", "pod.json", "log-main.txt"})

    def test_guaranteed_pod_keeps_request_equal_to_limit(self):
        _, cluster = self.post(ALERT, FakeCluster(qos="Guaranteed"))
        self.assertEqual(cluster.calls[0][1], {"limits": {"cpu": "10m"}, "requests": {"cpu": "10m"}})

    def test_pod_without_resources_is_not_resized(self):
        _, cluster = self.post(ALERT, FakeCluster(qos="BestEffort"))
        self.assertEqual(cluster.done(), ["block", "evidence", "label"])

    def test_one_failing_step_does_not_stop_the_others(self):
        status, cluster = self.post(ALERT, FakeCluster(fail={"resize", "evidence"}))
        self.assertEqual((status, cluster.done()), (204, ["block", "label"]))

    def test_deployment_is_stopped_only_where_the_namespace_opted_in(self):
        _, opted_in = self.post(ALERT, FakeCluster(owned=True, opted_in=True))
        _, default = self.post(ALERT, FakeCluster(owned=True))
        self.assertIn(("scale", "web", 0), opted_in.calls)
        self.assertEqual(opted_in.done()[-2:], ["label", "scale"])  # evidence is saved first
        self.assertNotIn("scale", default.done())

    def replay(self, *alerts, **kwargs):
        """Send alerts to one webhook; return the cluster and what only the last alert caused."""
        cluster = FakeCluster(**kwargs)
        http = create_app(cluster, cluster, cluster, "t0ken").test_client()
        for alert in alerts:
            before = len(cluster.calls)
            self.assertEqual(http.post("/falco-alert", json=alert, headers={"X-Falco-Token": "t0ken"}).status_code, 204)
        return cluster, cluster.calls[before:]

    def test_second_alert_for_a_contained_pod_does_nothing(self):
        self.assertEqual(self.replay(ALERT, ALERT)[1], [])

    def test_a_label_the_pod_came_with_does_not_skip_containment(self):
        weak = self.altered(rule=DROPPED)
        forged = {"miner-response/first-signal": DROPPED}
        for alert, labels, notes, level in ((ALERT, "miner", None, "miner"), (weak, "miner", None, "miner"),
                                            (weak, "suspect", forged, "suspect"), (ALERT, "suspect", forged, "miner")):
            _, cluster = self.post(alert, FakeCluster(labels={"falco": labels}, annotations=notes))
            self.assertEqual(cluster.done(), ["resize", "block", "evidence", "label"])
            self.assertEqual(cluster.calls[-1][3], {"falco": level})

    def test_one_weak_signal_contains_a_suspect_but_keeps_its_deployment(self):
        for rule in (DROPPED, POOL_PORT):
            _, cluster = self.post(self.altered(rule=rule), FakeCluster(owned=True, opted_in=True))
            self.assertEqual(cluster.done(), ["resize", "block", "evidence", "label"])
            self.assertEqual(cluster.calls[-1][3], {"falco": "suspect"})

    def test_the_same_weak_signal_again_does_nothing(self):
        weak = self.altered(rule=DROPPED)
        self.assertEqual(self.replay(weak, weak)[1], [])

    def test_a_second_kind_of_signal_turns_a_suspect_into_a_miner(self):
        for alert in (self.altered(rule=POOL_PORT), ALERT):
            _, calls = self.replay(self.altered(rule=DROPPED), alert, owned=True, opted_in=True)
            self.assertEqual([c[0] for c in calls], ["label", "scale"])
            self.assertEqual(calls[0][3], {"falco": "miner"})

    def test_mining_options_are_a_strong_signal(self):
        _, cluster = self.post(self.altered(rule="Crypto Miner Options Detected"))
        self.assertEqual(cluster.calls[-1][3], {"falco": "miner"})

    def test_a_late_weak_signal_leaves_a_miner_alone(self):
        self.assertEqual(self.replay(ALERT, self.altered(rule=DROPPED))[1], [])

    def verdict(self, uid="pod-1"):
        return self.altered(rule="ML Mining Behaviour", pod_uid=uid)

    def send(self, *sent, **kwargs):
        """Send (token, alert) pairs to a webhook that also knows the model's token."""
        cluster = FakeCluster(**kwargs)
        http = create_app(cluster, cluster, cluster, "t0ken", ml_token="m0del").test_client()
        return cluster, [http.post("/falco-alert", json=a, headers={"X-Falco-Token": t}).status_code for t, a in sent]

    def test_each_token_only_sends_its_own_rules(self):
        cluster, statuses = self.send(("m0del", ALERT), ("m0del", self.altered(rule=DROPPED)), ("t0ken", self.verdict()))
        self.assertEqual((statuses, cluster.done()), ([403, 403, 403], []))
        self.assertEqual(self.post(self.verdict(), token="")[0], 401)  # no model token set: nothing to match

    def test_the_model_can_make_a_suspect_but_never_a_miner(self):
        weak, strong = self.altered(rule=DROPPED), ALERT
        for alerts, level in (([("m0del", self.verdict())], "suspect"),
                              ([("m0del", self.verdict())] * 2, "suspect"),
                              ([("m0del", self.verdict()), ("t0ken", weak)], "suspect"),
                              ([("t0ken", weak), ("m0del", self.verdict())], "suspect"),
                              ([("m0del", self.verdict()), ("t0ken", weak), ("t0ken", self.altered(rule=POOL_PORT))], "miner"),
                              ([("m0del", self.verdict()), ("t0ken", strong)], "miner")):
            cluster, _ = self.send(*alerts, owned=True, opted_in=True)
            self.assertEqual(cluster.pod.metadata.labels["falco"], level)
            self.assertEqual("scale" in cluster.done(), level == "miner")

    def test_a_verdict_about_a_replaced_pod_is_ignored(self):
        cluster, statuses = self.send(("m0del", self.verdict("older-pod")))
        self.assertEqual((statuses, cluster.done()), ([204], []))

    def test_missing_or_wrong_token_is_refused(self):
        for token in (None, "guess"):
            status, cluster = self.post(ALERT, token=token)
            self.assertEqual((status, cluster.done()), (401, []))

    def test_other_rules_unnamed_pods_and_system_namespaces_are_left_alone(self):
        for alert in (self.altered(rule="Terminal shell in container"),
                      self.altered(k8s_pod_name=None), self.altered(k8s_ns_name="kube-system")):
            status, cluster = self.post(alert)
            self.assertEqual((status, cluster.done()), (204, []))

    def test_a_recording_namespace_is_only_logged(self):
        for only, calls in ({"miner-lab"}, []), ({"ml-lab"}, ["resize", "block", "evidence", "label"]):
            cluster = FakeCluster()
            http = create_app(cluster, cluster, cluster, "t0ken", only).test_client()
            http.post("/falco-alert", json=ALERT, headers={"X-Falco-Token": "t0ken"})
            self.assertEqual(cluster.done(), calls)

    def test_empty_token_stops_startup(self):
        cluster = FakeCluster()
        with self.assertRaises(ValueError):
            create_app(cluster, cluster, cluster, "")


if __name__ == "__main__":
    unittest.main()
