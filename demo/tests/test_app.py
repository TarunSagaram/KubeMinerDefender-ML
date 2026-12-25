"""python -m unittest discover -s demo/tests     (runs anywhere, needs no cluster)"""
import http.client
import json
import pathlib
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import app  # noqa: E402

UID = "0a1b2c3d-0000-1111-2222-333344445555"


def pod(name, change="MODIFIED", uid=UID, cpu="200m", falco=None, ready=True, deleting=False, demo=None, **status):
    labels = {"demo": demo or name, **({"falco": falco} if falco else {})}
    return {"type": change, "object": {
        "metadata": {"name": name, "uid": uid, "labels": labels, **({"deletionTimestamp": "now"} if deleting else {})},
        "spec": {"containers": [{"name": "main", "resources": {"limits": {"cpu": cpu}}}]},
        "status": {"phase": "Running", "podIP": "10.0.0.9", "containerStatuses": [{"ready": ready, "state": {}}], **status}}}


class FeedTest(unittest.TestCase):
    def setUp(self):
        self.told = []
        self.feed = app.Feed(lambda kind, **d: self.told.append({"kind": kind, **d}))

    def test_a_miner_is_caught_and_goes(self):
        for change in (pod("xmrig-5d8f-abc", "ADDED", ready=False, demo="xmrig"), pod("xmrig-5d8f-abc", demo="xmrig"),
                       pod("xmrig-5d8f-abc", demo="xmrig"),  # nothing new, so nothing told
                       pod("xmrig-5d8f-abc", demo="xmrig", falco="miner", cpu="10m"),
                       pod("xmrig-5d8f-abc", demo="xmrig", falco="miner", cpu="10m", deleting=True),
                       pod("xmrig-5d8f-abc", "DELETED", demo="xmrig", falco="miner", cpu="10m")):
            self.feed.pod(change)
        self.assertEqual([(e["name"], e["state"], e["level"], e["limit"]) for e in self.told],
                         [("xmrig", "starting", None, 200), ("xmrig", "running", None, 200), ("xmrig", "running", "miner", 10),
                          ("xmrig", "stopping", "miner", 10), ("xmrig", "gone", "miner", 10)])

    def test_the_end_of_an_older_pod_does_not_hide_the_new_one(self):
        self.feed.pod(pod("report-sync", uid="new"))
        self.feed.pod(pod("report-sync", "DELETED", uid="old"))
        self.assertEqual([e["state"] for e in self.told], ["running"])

    def test_a_pod_that_left_while_nobody_watched(self):
        self.feed.pod(pod("report-sync"))
        self.feed.pod(pod("web-shop", uid="other"))
        self.feed.unseen = {"report-sync", "web-shop"}
        self.feed.pod(pod("web-shop", uid="other"))
        self.feed.drop_unseen()
        self.assertEqual([(e["name"], e["state"]) for e in self.told[2:]], [("report-sync", "gone")])

    def test_a_pod_that_ran_out_of_memory(self):
        self.feed.pod(pod("video-encoder", ready=False, phase="Failed",
                          containerStatuses=[{"ready": False, "state": {"terminated": {"reason": "OOMKilled"}}}]))
        self.assertEqual((self.told[0]["state"], self.told[0]["why"]), ("ended", "OOMKilled"))

    def test_log_lines(self):
        line = json.dumps({"at": "1", "event": "labelled", "namespace": "demo", "pod": "xmrig-5d8f-abc", "level": "miner"})
        for text in (line, line, line.replace("demo", "shop"), line.replace("xmrig", "other"), "{broken", "* Running on", ""):
            self.feed.webhook(text)
        self.assertEqual([(e["name"], e["step"], e["level"]) for e in self.told], [("xmrig", "labelled", "miner")])
        self.feed.scorer(json.dumps({"at": "2", "event": "watching", "namespace": "demo", "pod": "report-sync"}))
        self.feed.scorer(json.dumps({"at": "3", "event": "verdict", "namespace": "demo", "pod": "report-sync", "mining": True, "scores": [1.0]}))
        self.assertEqual([e["kind"] for e in self.told[1:]], ["watch", "verdict"])

    def test_cpu(self):
        self.feed.pod(pod("report-sync"))
        path = f"/sys/fs/cgroup/kubepods.slice/kubepods-pod{UID.replace('-', '_')}.slice/cpu.stat:usage_usec "
        for text in ("100.00 5.0", path + "1000000", "102.00 5.0", path + "1300000", "103.00 5.0"):
            self.feed.cpu(text)
        self.assertEqual([e["used"] for e in self.told if e["kind"] == "cpu"], [{"report-sync": 150.0}])

    def test_shares_name_the_miner(self):
        self.feed.pod(pod("report-sync"))
        self.feed.share("share accepted 10.0.0.9")
        self.feed.share("something else")
        self.assertEqual(self.told[1:], [{"kind": "share", "name": "report-sync", "total": 1}])


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.commands = []
        patch = mock.patch.object(app.Demo, "run", side_effect=lambda *w: self.commands.append(w) or mock.Mock(returncode=0))
        patch.start()
        self.addCleanup(patch.stop)
        self.demo = app.Demo()
        self.server, self.key = app.serve(self.demo, 0)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def ask(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        c.request(method, path, json.dumps(body) if body is not None else None, {k.replace("_", "-"): v for k, v in headers.items()})
        r = c.getresponse()
        return r.status, r.read().decode()

    def test_only_the_page_it_served_may_press_buttons(self):
        self.demo.stage = "live"
        self.assertIn(self.key, self.ask("GET", "/")[1])
        self.assertEqual(self.ask("POST", "/press", {"do": "miners"})[0], 403)
        self.assertEqual(self.ask("POST", "/press", {"do": "miners"}, X_Demo_Key="guess")[0], 403)
        self.assertEqual(self.ask("GET", "/", Host="evil.example")[0], 403)
        self.assertEqual(self.ask("POST", "/press", {"do": "miners"}, X_Demo_Key=self.key, Host="evil.example")[0], 403)
        self.assertEqual(self.commands, [])

    def test_only_the_fixed_buttons_exist(self):
        self.demo.stage = "live"
        for body in ({"do": "finish"}, {"do": "remove"}, {"do": "remove", "pod": "coredns"}, {"do": "remove", "pod": "xmrig; reboot"},
                     {"do": "prepare"}, {"do": ["miners"]}, [], {}, "x"):
            self.assertEqual(self.ask("POST", "/press", body, X_Demo_Key=self.key)[0], 400, body)
        self.assertEqual(self.commands, [])
        self.assertEqual(self.ask("POST", "/press", {"do": "honest"}, X_Demo_Key=self.key)[0], 204)

    def test_no_cluster_buttons_outside_the_live_demo(self):
        for stage in ("home", "replay", "preparing"):
            self.demo.stage = stage
            self.assertEqual(self.ask("POST", "/press", {"do": "miners"}, X_Demo_Key=self.key)[0], 400)


class CleaningUpTest(unittest.TestCase):
    def finish(self, demo):
        with mock.patch.object(app.Demo, "run") as run:
            demo.finish()
        return [c.args for c in run.call_args_list]

    def test_only_what_was_used_is_cleaned(self):
        demo = app.Demo()
        self.assertEqual(self.finish(demo), [])

    def test_cleaned_even_when_closed_from_the_home_screen(self):
        demo = app.Demo()
        demo.touched = True
        demo.home()
        self.assertEqual(self.finish(demo), [("finish",)])
        demo.started_cluster = True
        self.assertEqual(self.finish(demo), [("finish", "stop")])


if __name__ == "__main__":
    unittest.main()
