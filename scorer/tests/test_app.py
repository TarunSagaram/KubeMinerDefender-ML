import pathlib
import random
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).parents[1]))
from app import AGAIN, SWEEP, Queue, create_app, judge  # noqa: E402


def pod(name, ns="shop", label=None):
    return {"uid": f"uid-{name}", "name": name, "namespace": ns, "label": label}


def window(usage=1_000_000):
    return {"at": 10, "usage": usage, "user": usage, "system": 0, "throttled": 0, "rx": 0, "tx": 0, "limit": 0.2,
            "processes": 1, "threads": 1, "calls": {"7,1": 20}, "pairs": {"1,1": 19}, "cpu": {"7,7": 100}}


class QueueTest(unittest.TestCase):
    def setUp(self):
        random.seed(1)
        self.now, self.pods, self.busy = 1_000_000.0, [], set()
        self.queue = Queue(lambda node: self.pods, lambda: self.busy, ["skipped"], clock=lambda: self.now)

    def names(self, steps, step=65):
        out = []
        for _ in range(steps):
            chosen = self.queue.next("node")
            out.append((chosen["name"], chosen["reason"]) if chosen else None)
            self.now += step
        return out

    def test_system_skipped_and_contained_pods_are_never_watched(self):
        self.pods = [pod("a", "falco"), pod("b", "kube-system"), pod("c", "skipped"), pod("d", label="suspect")]
        self.busy = {(p["namespace"], p["name"]) for p in self.pods}
        self.assertEqual(set(self.names(200)), {None})

    def test_a_busy_pod_is_watched_at_once_but_not_all_the_time(self):
        self.pods, self.busy = [pod("a")], {("shop", "a")}
        self.assertEqual(self.names(1), [("a", "cpu")])
        self.assertEqual(self.names(int(AGAIN / 65) - 1).count(("a", "cpu")), 0)

    def test_quiet_pods_get_a_turn_even_when_many_pods_are_busy(self):
        self.pods = [pod(f"busy-{i}") for i in range(30)] + [pod("quiet")]
        self.busy = {("shop", f"busy-{i}") for i in range(30)}
        seen = self.names(int(3 * SWEEP / 65))
        self.assertIn(("quiet", "sweep"), seen)

    def test_every_pod_is_swept_at_times_that_vary(self):
        self.pods = [pod("a")]
        times = [i for i, c in enumerate(self.names(int(10 * SWEEP / 65))) if c]
        gaps = {b - a for a, b in zip(times, times[1:])}
        self.assertGreater(len(times), 6)
        self.assertGreater(len(gaps), 3)


class AppTest(unittest.TestCase):
    def setUp(self):
        self.reports = []
        queue = Queue(lambda node: [pod("a")], lambda: {("shop", "a")})
        app = create_app(queue, lambda rows: [0.9] * len(rows), 0.5, "s3nsor", lambda *a: self.reports.append(a))
        self.http, self.auth = app.test_client(), {"X-Sensor-Token": "s3nsor"}

    def test_mining_needs_four_of_six_windows(self):
        for high, mining in (3, False), (4, True):
            scores = [0.9] * high + [0.1] * (6 - high)
            self.assertEqual(judge([window()] * 6, lambda rows: scores, 0.5)[0], mining)

    def test_a_verdict_is_reported_for_the_pod_that_was_handed_out(self):
        self.assertEqual(self.http.get("/next?node=n", headers=self.auth).get_json()["uid"], "uid-a")
        self.assertEqual(self.http.post("/windows/uid-a", json=[[window()] * 6], headers=self.auth).status_code, 204)
        self.assertEqual(self.reports[0][0]["name"], "a")

    def test_counts_nobody_asked_for_are_refused(self):
        self.assertEqual(self.http.post("/windows/uid-x", json=[[window()] * 6], headers=self.auth).status_code, 404)
        self.assertEqual(self.http.get("/next?node=n").status_code, 401)
        self.assertEqual(self.reports, [])

    def test_too_few_windows_give_no_verdict(self):
        self.http.get("/next?node=n", headers=self.auth)
        self.http.post("/windows/uid-a", json=[[window()] * 3], headers=self.auth)
        self.assertEqual(self.reports, [])


if __name__ == "__main__":
    unittest.main()
