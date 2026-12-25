#!/usr/bin/env python3
"""The live demo: one window that shows the real cluster catching miners, or a recorded run.

Runs on Windows with nothing but Python's standard library, and is what CryptojackDemo.exe contains.

usage: app.py                 open the demo window and choose there
       app.py --live          prepare the cluster at once
       app.py --replay        play the recorded run at once
       app.py --no-window     only print the address (for VS Code's own browser)
       app.py --stop          remove the demo from the cluster and stop the cluster"""
import argparse
import datetime
import http.server
import json
import os
import pathlib
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser

BUNDLE = pathlib.Path(getattr(sys, "_MEIPASS", pathlib.Path(__file__).resolve().parent))
RECORDED = BUNDLE / "recorded-run.jsonl"
HIDDEN = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
PORT = 8765
HONEST = ["web-shop", "orders-api", "video-encoder", "visitors"]
MINERS = ["xmrig", "report-sync", "backup-job"]
DOES = {"honest", "miners", "decoy", "clean"}         # buttons without a pod
ON_POD = {"remove", "release"}                        # buttons about one pod
EDGE = [pathlib.Path(os.environ.get(v, "C:/")) / "Microsoft/Edge/Application/msedge.exe"
        for v in ("ProgramFiles(x86)", "ProgramFiles")]


def find_project():
    """The folder with demo/cluster.sh, looked for around this program. None on another computer."""
    here = pathlib.Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve()
    return next((p for p in here.parents if (p / "demo" / "cluster.sh").is_file()), None)


PROJECT = find_project()


def cluster(*words):
    """The command line that runs one of cluster.sh's fixed words in Ubuntu."""
    path = PROJECT.as_posix()  # C:/x/y is /mnt/c/x/y there
    return ["wsl", "-d", "Ubuntu", "--", "bash", f"/mnt/{path[0].lower()}{path[2:]}/demo/cluster.sh", *words]


class Story:
    """Everything that happened, in order. Each window gets it from the start, then follows along."""

    def __init__(self):
        self.changed, self.events, self.number, self.start, self.file = threading.Condition(), [], 0, time.monotonic(), None

    def tell(self, kind, t=None, **details):
        with self.changed:
            event = {"t": round(time.monotonic() - self.start, 2) if t is None else t, "kind": kind, **details}
            self.events.append(event)
            if self.file:
                self.file.write(json.dumps(event) + "\n")
                self.file.flush()
            self.changed.notify_all()

    def restart(self, mode, record_to=None, **details):
        with self.changed:
            self.close_file()
            self.events, self.start, self.number = [], time.monotonic(), self.number + 1
            if record_to:
                record_to.parent.mkdir(exist_ok=True)
                self.file = open(record_to, "w", encoding="utf-8", newline="\n")
        self.tell("mode", mode=mode, **details)

    def close_file(self):
        if self.file:
            self.file.close()
            self.file = None

    def follow(self):
        """Yields events for ever; None means nothing new for a while."""
        number, sent = self.number, 0
        while True:
            with self.changed:
                if number == self.number and sent >= len(self.events):
                    self.changed.wait(10)
                if number != self.number:
                    number, sent = self.number, 0
                news = self.events[sent:]
                sent += len(news)
            yield from news or [None]


class Feed:
    """Turns what the cluster prints into events. One method for each source; no source is trusted to be complete."""

    def __init__(self, tell):
        self.tell, self.pods, self.names, self.ips = tell, {}, {}, {}
        self.usage, self.uptime, self.reading = {}, None, None
        self.seen, self.shares, self.unseen = set(), 0, set()

    def name_of(self, pod):
        """xmrig-5d8f-abcde is shown as xmrig"""
        return self.names.get(pod) or next((n for n in HONEST + MINERS if str(pod).startswith(n)), None)

    def pod(self, change):
        pod = change["object"]
        meta, status = pod.get("metadata", {}), pod.get("status", {})
        name, uid = meta.get("labels", {}).get("demo"), meta.get("uid")
        if not name:
            return
        self.names[meta["name"]] = name
        self.unseen.discard(name)
        if status.get("podIP"):
            self.ips[status["podIP"]] = name
        gone, old = change["type"] == "DELETED", self.pods.get(name)
        if old and old["uid"] != uid and gone:
            return  # an earlier pod of the same name; a newer one has taken its place
        containers = status.get("containerStatuses") or []
        stopped = [c["state"]["terminated"].get("reason", "") for c in containers if "terminated" in c.get("state", {})]
        state = ("gone" if gone else "stopping" if meta.get("deletionTimestamp") else
                 "ended" if status.get("phase") in ("Failed", "Succeeded") else
                 "running" if containers and all(c.get("ready") for c in containers) else "starting")
        limit = sum(milli(c.get("resources", {}).get("limits", {}).get("cpu", "0")) for c in pod["spec"]["containers"])
        new = {"uid": uid, "state": state, "level": meta["labels"].get("falco"), "limit": limit,
               "why": (stopped or [status.get("reason") or ""])[0] if state == "ended" else ""}
        if new != old:
            self.pods[name] = new
            self.tell("pod", name=name, miner=name in MINERS, **{k: v for k, v in new.items() if k != "uid"})

    def drop_unseen(self):
        for name in self.unseen:
            pod = self.pods[name] = {**self.pods[name], "state": "gone"}
            self.tell("pod", name=name, miner=name in MINERS, **{k: v for k, v in pod.items() if k != "uid"})
        self.unseen = set()

    def ours(self, line):
        """A log line as an event about a demo pod, once. A reconnected log repeats its last lines."""
        if not line.startswith("{") or line in self.seen:
            return None
        self.seen.add(line)
        try:
            event = json.loads(line)
        except ValueError:
            return None
        return event if event.get("namespace") == "demo" and self.name_of(event.get("pod")) else None

    def webhook(self, line):
        e = self.ours(line)
        if e and e["event"] in ("received", "cpu", "network", "evidence", "labelled", "owner"):
            self.tell("response", name=self.name_of(e["pod"]), step=e["event"], rule=e.get("rule"),
                      level=e.get("level"), result=e.get("result"), error=e.get("error"))

    def scorer(self, line):
        e = self.ours(line)
        if e and e["event"] == "watching":
            self.tell("watch", name=self.name_of(e["pod"]), seconds=60)
        elif e and e["event"] == "verdict":
            self.tell("verdict", name=self.name_of(e["pod"]), mining=e["mining"], scores=e["scores"])

    def share(self, line):
        if line.startswith("share accepted"):
            self.shares += 1
            self.tell("share", name=self.ips.get(line.split()[-1]), total=self.shares)

    def cpu(self, line):
        """/proc/uptime, then one line for each pod with the CPU time it has used so far"""
        used = re.match(r".*-pod([0-9a-f_-]{36})\.slice/cpu\.stat:usage_usec (\d+)", line)
        if used and self.reading is not None:
            self.reading[used[1].replace("_", "-")] = int(used[2])
        elif re.match(r"[\d.]+ [\d.]+$", line):
            self.finish_reading()
            self.reading, self.now = {}, float(line.split()[0])

    def finish_reading(self):
        if self.reading is None:
            return
        if self.uptime and self.now > self.uptime:
            by_uid = {p["uid"]: n for n, p in self.pods.items() if p["state"] != "gone" and n != "pool"}
            self.tell("cpu", used={by_uid[u]: round((v - self.usage[u]) / (self.now - self.uptime) / 1000, 1)
                                   for u, v in self.reading.items() if u in by_uid and u in self.usage})
        self.usage, self.uptime = self.reading, self.now


def milli(cpu):
    return int(cpu[:-1]) if cpu.endswith("m") else int(float(cpu) * 1000)


class Demo:
    def __init__(self):
        self.story, self.running, self.started_cluster, self.touched = Story(), [], False, False
        self.stage, self.turn, self.speed, self.buttons = "home", 0, 1, threading.Lock()
        self.home()

    # --- choosing what to show
    def begin(self, stage):
        """Whatever ran before stops. Returns this turn's number, so that old threads can tell they are old."""
        self.turn, self.stage = self.turn + 1, stage
        for process in self.running:
            process.kill()
        self.running = []
        return self.turn

    def home(self):
        self.begin("home")
        self.story.restart("home", can_go_live=PROJECT is not None, can_replay=RECORDED.is_file())

    def live(self):
        turn = self.begin("preparing")
        self.story.restart("preparing")
        threading.Thread(target=self.prepare, args=(turn,), daemon=True).start()

    def prepare(self, turn):
        failed, ready, self.touched = None, False, True
        with self.buttons:
            pass  # an earlier demo may still be cleaning up
        try:
            for line in self.lines(turn, "prepare"):
                word = line.split()
                if word[:1] == ["STARTED"]:
                    self.started_cluster = True
                elif word[:1] == ["STEP"] and len(word) >= 3:
                    self.story.tell("step", name=word[1], state=word[2], detail=" ".join(word[3:]))
                    failed = word[1] if word[2] == "failed" else None
                    ready = word[1:3] == ["pool", "ok"]
        except OSError as e:  # no WSL on this computer
            failed = str(e)
        if turn != self.turn:
            return
        if failed or not ready:
            self.story.tell("not_ready", part=failed or "Ubuntu")
            return
        now = datetime.datetime.now()
        self.stage = "live"
        self.story.restart("live", PROJECT / "demo" / "runs" / f"{now:%Y%m%d-%H%M%S}.jsonl", date=f"{now:%d %B %Y, %H:%M}")
        feed = Feed(self.story.tell)
        for source, take in (("webhook", feed.webhook), ("scorer", feed.scorer), ("shares", feed.share), ("cpu", feed.cpu)):
            threading.Thread(target=self.listen, args=(turn, source, take), daemon=True).start()
        threading.Thread(target=self.watch_pods, args=(turn, feed), daemon=True).start()

    def lines(self, turn, *words):
        process = subprocess.Popen(cluster(*words), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", **HIDDEN)
        self.running.append(process)
        for line in process.stdout:
            if turn != self.turn:
                process.kill()
                return
            yield line.rstrip()
        process.wait()

    def listen(self, turn, source, take):
        while turn == self.turn:  # logs end when their pod restarts; pick them up again
            for line in self.lines(turn, source):
                take(line)
            time.sleep(1)

    def watch_pods(self, turn, feed):
        while turn == self.turn:
            feed.unseen = {n for n, p in feed.pods.items() if p["state"] != "gone"}
            late = threading.Timer(5, feed.drop_unseen)  # what left while the watch was down is never reported
            late.start()
            for line in self.lines(turn, "pods"):  # one JSON object on each line
                if line.startswith("{"):
                    feed.pod(json.loads(line))
            late.cancel()
            time.sleep(1)

    def replay(self):
        if not RECORDED.is_file():
            return
        turn = self.begin("replay")
        events = [json.loads(line) for line in RECORDED.read_text(encoding="utf-8").splitlines()]
        self.speed = 1
        self.story.restart("replay", date=events[0]["date"], speed=1, length=events[-1]["t"])

        def play():
            at = 0.0
            for event in events[1:]:
                while at < event["t"]:
                    nap = min(0.1, (event["t"] - at) / self.speed)
                    time.sleep(nap)
                    if turn != self.turn:
                        return
                    at += nap * self.speed
                self.story.tell(**event)
            self.story.tell("end", t=events[-1]["t"])
        threading.Thread(target=play, daemon=True).start()

    # --- the buttons
    def press(self, do, pod=None, speed=None):
        """Returns False for anything that is not a button of the current screen."""
        if do == "home":
            if self.stage == "live":
                threading.Thread(target=self.button, args=("clean",), daemon=True).start()
            self.home()
        elif do == "live" and self.stage in ("home", "preparing") and PROJECT:
            self.live()
        elif do == "replay":
            self.replay()
        elif do == "speed" and self.stage == "replay" and speed in (1, 2, 4):
            self.speed = speed
            self.story.tell("speed", t=self.story.events[-1]["t"], speed=speed)
        elif self.stage == "live" and (do in DOES or do in ON_POD and pod in HONEST + MINERS):
            words = (do, pod) if do in ON_POD else (do,)
            self.story.tell("press", do=do, name=pod)
            threading.Thread(target=self.button, args=words, daemon=True).start()
        else:
            return False
        return True

    def button(self, *words):
        with self.buttons:
            r = self.run(*words)
        if r.returncode:
            self.story.tell("problem", do=words[0], text=r.stderr.strip()[-300:])

    @staticmethod
    def run(*words):
        return subprocess.run(cluster(*words), capture_output=True, text=True, encoding="utf-8", errors="replace",
                              stdin=subprocess.DEVNULL, **HIDDEN)

    def finish(self):
        """Leave the cluster as it was found: no demo pods, and stopped if the demo started it."""
        self.begin("over")
        self.story.close_file()
        if PROJECT and self.touched:
            self.run("finish", *(["stop"] if self.started_cluster else []))


def make_handler(demo, key, port):
    page = (BUNDLE / "index.html").read_text(encoding="utf-8").replace("__KEY__", key)
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class Handler(http.server.BaseHTTPRequestHandler):
        def answer(self, status, body=b"", kind="text/plain"):
            self.send_response(status)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.headers.get("Host") not in hosts:  # another site's name pointing at this computer
                return self.answer(403)
            if self.path == "/":
                return self.answer(200, page.encode(), "text/html")
            if self.path != "/events":
                return self.answer(404)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                for event in demo.story.follow():
                    self.wfile.write(b": still here\n\n" if event is None else f"data: {json.dumps(event)}\n\n".encode())
                    self.wfile.flush()
            except OSError:
                pass  # the window was closed

        def do_POST(self):
            if self.headers.get("Host") not in hosts or not secrets.compare_digest(self.headers.get("X-Demo-Key", "").encode(), key.encode()):
                return self.answer(403)
            try:
                asked = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 1000)))
                ok = self.path == "/press" and demo.press(asked.get("do"), asked.get("pod"), asked.get("speed"))
            except (ValueError, AttributeError, TypeError):
                ok = False
            self.answer(204 if ok else 400)

        def log_message(self, *args):
            pass

    return Handler


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False


def serve(demo, port=PORT):
    key = secrets.token_urlsafe(24)
    for p in (port, 0):  # the usual port, or any free one
        try:
            server = Server(("127.0.0.1", p), http.server.BaseHTTPRequestHandler)
            break
        except OSError:
            if not p:
                raise
    server.RequestHandlerClass = make_handler(demo, key, server.server_port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, key


def show(address):
    """Open the window and wait until it is closed."""
    edge = next((e for e in EDGE if e.is_file()), None)
    if not edge:
        webbrowser.open(address)
        wait_for_ctrl_c()
        return
    profile = tempfile.mkdtemp(prefix="cryptojack-demo-")
    try:
        subprocess.run([str(edge), f"--app={address}", f"--user-data-dir={profile}", "--no-first-run",
                        "--no-default-browser-check", "--window-size=1400,900", "--start-maximized"], **HIDDEN)
    except KeyboardInterrupt:
        pass
    finally:
        shutil.rmtree(profile, ignore_errors=True)


def wait_for_ctrl_c():
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass


def main():
    parser = argparse.ArgumentParser(description="Live demo of the cryptojacking defense")
    for option in ("live", "replay", "no-window", "stop"):
        parser.add_argument(f"--{option}", action="store_true")
    args = parser.parse_args()
    if sys.stdout is None:  # the .exe has no console
        sys.stdout = sys.stderr = open(os.devnull, "w")
    if args.stop:
        print("Removing the demo and stopping the cluster ...", flush=True)
        r = Demo.run("finish", "stop") if PROJECT else None
        print("Done." if r and not r.returncode else "That did not work: " + (r.stderr if r else "project folder not found"))
        return
    demo = Demo()
    server, _ = serve(demo)
    address = f"http://127.0.0.1:{server.server_port}/"
    print(f"The demo is at {address}", flush=True)
    if args.live or args.replay:
        demo.press("live" if args.live else "replay")
    try:
        wait_for_ctrl_c() if args.no_window else show(address)
    finally:
        print("Cleaning up ...", flush=True)
        demo.finish()


if __name__ == "__main__":
    main()
