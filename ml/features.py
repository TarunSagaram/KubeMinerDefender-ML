"""Turn raw sensor windows into numbers a model can use. Training and the live scorer both use this file.

Names, images, ports, addresses, times and the pod's own limit are never features: with them a model
would learn this lab instead of learning what mining looks like. Round 1 showed the same trap with single
system calls: the models learned epoll_pwait, which XMRig's event library makes and so does Node.js. So calls are
grouped by what they are for, and only the process that uses the most CPU is looked at. That also
keeps a miner visible beside a busy service, whose own calls would otherwise drown it."""
import math

# x86-64 system calls by purpose
KINDS = {
    "wait": (7, 23, 34, 35, 230, 232, 270, 271, 281, 441),          # poll, select, pause, sleep, epoll
    "network": (41, 42, 43, 44, 45, 46, 47, 48, 288, 299, 307),     # socket, connect, send, receive, accept
    "file": (2, 3, 4, 5, 6, 8, 17, 18, 40, 72, 74, 75, 79, 82, 87, 89, 217, 257, 262, 263, 332),
    "stream": (0, 1, 19, 20),                                       # read and write: files, pipes or sockets
    "memory": (9, 10, 11, 12, 25, 28),
    "threads": (24, 56, 57, 58, 59, 60, 61, 202, 231, 247, 435)}    # futex, yield, clone, exec, exit, wait
KIND_OF = {number: kind for kind, numbers in KINDS.items() for number in numbers}


def _entropy(counts):
    total = sum(counts)
    return -sum(c / total * math.log2(c / total) for c in counts if c) if total else 0.0


def window_features(w, neighbour=None):
    seconds, cpu = w["at"], w["usage"] / 1e6
    cores = cpu / seconds
    busy, threads, calls = {}, {}, {}
    for key, n in w["cpu"].items():
        process, _ = key.split(",")
        busy[process] = busy.get(process, 0) + n
        threads.setdefault(process, []).append(n)
    top = max(busy, key=busy.get) if busy else None
    for key, n in w["calls"].items():
        process, call = key.split(",")
        if process == top:
            calls[int(call)] = n
    share = busy[top] / sum(busy.values()) if busy else 0.0
    top_cpu = max(cpu * share, 1e-2)
    f = {
        "cpu_of_limit": cores / w["limit"] if w["limit"] else cores,
        "user_share": w["user"] / max(1, w["usage"]),
        "cpu_change": abs(cores - neighbour["usage"] / 1e6 / neighbour["at"]) / max(cores, 1e-2) if neighbour else 0.0,
        "rx_per_s": math.log1p(w["rx"] / seconds), "tx_per_s": math.log1p(w["tx"] / seconds),
        "top_cpu_share": share,
        "top_busy_threads": math.log1p(sum(n * 20 >= busy[top] for n in threads[top])) if busy else 0.0,
        "top_calls_per_cpu_s": math.log1p(sum(calls.values()) / top_cpu) if busy else 0.0,
        "top_call_entropy": _entropy(calls.values()),
    }
    for kind in KINDS:
        n = sum(c for number, c in calls.items() if KIND_OF.get(number) == kind)
        f[f"top_{kind}_per_s"] = math.log1p(n / seconds)
    f["top_other_per_s"] = math.log1p(sum(c for number, c in calls.items() if number not in KIND_OF) / seconds)
    return f


def run_features(windows):
    """One feature dict per window. Steadiness compares a window with the one before it."""
    return [window_features(w, windows[i - 1] if i else (windows[1] if len(windows) > 1 else None))
            for i, w in enumerate(windows)]


NAMES = sorted(window_features({"at": 10, "usage": 1, "user": 1, "rx": 0, "tx": 0, "limit": 1, "calls": {}, "cpu": {}}))


def vector(features):
    return [float(features[name]) for name in NAMES]
