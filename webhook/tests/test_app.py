import copy
import json
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).parents[1]))
from app import create_app  # noqa: E402

ALERT = json.loads((pathlib.Path(__file__).parent / "fixtures" / "miner-alert.json").read_text())


class FakeApi:
    def __init__(self):
        self.patched = []

    def patch_namespaced_pod(self, pod, ns, body):
        self.patched.append((ns, pod, body["metadata"]["labels"]))


class WebhookTest(unittest.TestCase):
    def post(self, alert, token="t0ken"):
        api = FakeApi()
        http = create_app(api, "t0ken").test_client()
        headers = {"X-Falco-Token": token} if token is not None else {}
        return http.post("/falco-alert", json=alert, headers=headers).status_code, api.patched

    def altered(self, **changes):
        alert = copy.deepcopy(ALERT)
        for key, value in changes.items():
            if key == "rule":
                alert["rule"] = value
            else:
                alert["output_fields"][key.replace("_", ".")] = value
        return alert

    def test_real_miner_alert_labels_the_pod(self):
        self.assertEqual(self.post(ALERT), (204, [("miner-lab", "by-name", {"falco": "miner"})]))

    def test_missing_or_wrong_token_is_refused(self):
        self.assertEqual(self.post(ALERT, token=None), (401, []))
        self.assertEqual(self.post(ALERT, token="guess"), (401, []))

    def test_other_rules_never_label(self):
        self.assertEqual(self.post(self.altered(rule="Terminal shell in container")), (204, []))

    def test_alert_without_pod_name_is_ignored(self):
        self.assertEqual(self.post(self.altered(k8s_pod_name=None)), (204, []))

    def test_system_namespace_is_left_alone(self):
        self.assertEqual(self.post(self.altered(k8s_ns_name="kube-system")), (204, []))

    def test_empty_token_stops_startup(self):
        with self.assertRaises(ValueError):
            create_app(FakeApi(), "")


if __name__ == "__main__":
    unittest.main()
