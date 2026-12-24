#!/usr/bin/env python3
"""Live progress bar for ml/record.py: progress.py LOG_FILE [once]"""
import re
import sys
import time

begun = done0 = None
while True:
    text = open(sys.argv[1]).read()
    total = int((re.findall(r"^(\d+) runs to record", text, re.M) or [0])[-1])
    lines = re.findall(r"^\[(\d+)/\d+\] (\w+)\s+([\w-]+)", text, re.M)
    done, failed = len(lines), sum(x[1] == "FAIL" for x in lines)
    if begun is None:
        begun, done0 = time.time(), done
    left = ""
    if done > done0:
        left = f"  about {(total - done) * (time.time() - begun) / (done - done0) / 60:.0f} min left"
    full = 30 * done // max(1, total)
    print(f"\rRecording [{'█' * full}{'░' * (30 - full)}] {done}/{total} runs, {failed} failed{left}   ", end="", flush=True)
    if "once" in sys.argv or (total and done >= total):
        print()
        break
    time.sleep(5)
