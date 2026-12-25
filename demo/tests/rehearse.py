#!/usr/bin/env python3
"""Give the live demo by itself, against a demo program that is already running, and judge the ending.
usage: rehearse.py [ROUNDS] [SECONDS_BETWEEN_HONEST_AND_MINERS] [ADDRESS]"""
import json
import pathlib
import re
import sys
import threading
import time
import urllib.request

ROUNDS = int(sys.argv[1]) if len(sys.argv) > 1 else 1
PAUSE = int(sys.argv[2]) if len(sys.argv) > 2 else 60
ADDRESS = sys.argv[3] if len(sys.argv) > 3 else "http://127.0.0.1:8765"
KEY = re.search(r'KEY = "(.+?)"', urllib.request.urlopen(ADDRESS + "/").read().decode())[1]
HONEST = ["web-shop", "orders-api", "video-encoder", "visitors"]
events = []


def listen():
    for line in urllib.request.urlopen(ADDRESS + "/events"):
        if line.startswith(b"data: "):
            event = json.loads(line[6:])
            if event["kind"] == "mode":
                events.clear()
            events.append(event)


def press(do, pod=None):
    urllib.request.urlopen(urllib.request.Request(ADDRESS + "/press", json.dumps({"do": do, "pod": pod}).encode(), {"X-Demo-Key": KEY}))


def wait(seconds, **wanted):
    """The first event with these values, or None"""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        for event in list(events):
            if all(event.get(k) == v for k, v in wanted.items()):
                return event
        time.sleep(0.3)
    return None


threading.Thread(target=listen, daemon=True).start()
good = 0
for n in range(ROUNDS):
    began, wrong = time.monotonic(), []

    def expect(event, text):
        if not event:
            wrong.append(text)
        return event["t"] if event else float("nan")

    press("home")
    time.sleep(3)
    press("live")
    expect(wait(400, kind="mode", mode="live"), "cluster ready")
    ready = time.monotonic() - began
    press("honest")
    for name in HONEST:
        expect(wait(90, kind="pod", name=name, state="running"), f"{name} running")
    time.sleep(PAUSE)
    press("miners")
    start = expect(wait(10, kind="press", do="miners"), "miners launched")
    slowed = expect(wait(90, kind="response", name="xmrig", step="cpu"), "xmrig slowed")
    gone = expect(wait(90, kind="pod", name="xmrig", state="gone"), "xmrig shut down")
    marked = expect(wait(420, kind="pod", name="report-sync", level="suspect", limit=10), "report-sync marked and slowed")
    time.sleep(10)
    if [e for e in events if e["kind"] == "pod" and e["name"] == "report-sync" and e["state"] in ("gone", "ended")]:
        wrong.append("report-sync kept until a person decides")
    press("remove", "report-sync")
    expect(wait(30, kind="pod", name="report-sync", state="gone"), "report-sync removed")
    time.sleep(5)
    last = {e["name"]: e for e in events if e["kind"] == "pod"}
    wrong += [f"{x} still running and unmarked" for x in HONEST if x not in last or last[x]["state"] != "running" or last[x]["level"]]
    wrong += [f"problem: {e['text']}" for e in events if e["kind"] == "problem"]
    wrong += [f"false alarm: {e['name']}" for e in events if e["kind"] == "verdict" and e["mining"] and e["name"] in HONEST]
    shares, seconds = sum(e["kind"] == "share" for e in events), sum(e["kind"] == "cpu" for e in events)
    good += not wrong
    print(f"{'GOOD' if not wrong else 'BAD '} run {n + 1}: ready after {ready:.0f} s; after launch: xmrig slowed {slowed - start:.1f} s, "
          f"shut down {gone - start:.1f} s, report-sync marked {marked - start:.0f} s; {shares} shares, {seconds} CPU readings"
          + "".join(f"\n     MISSING {w}" for w in wrong), flush=True)
press("home")
print(f"{good} of {ROUNDS} runs ended as they should")
sys.exit(good != ROUNDS)
