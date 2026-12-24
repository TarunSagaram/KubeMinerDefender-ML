"""Turn raw sensor windows into numbers a model can use. Training and the live scorer both use this file.

Names, images, ports, addresses, times and the pod's own limit are never features: with them a model
would learn this lab instead of learning what mining looks like."""
import math

# x86-64 numbers of system calls common in services, tools and miners
CALLS = {0: "read", 1: "write", 3: "close", 7: "poll", 8: "lseek", 9: "mmap", 11: "munmap", 12: "brk", 14: "sigprocmask",
         17: "pread", 18: "pwrite", 20: "writev", 24: "sched_yield", 28: "madvise", 35: "nanosleep", 39: "getpid",
         44: "sendto", 45: "recvfrom", 46: "sendmsg", 47: "recvmsg", 56: "clone", 59: "execve", 61: "wait4",
         62: "kill", 186: "gettid", 202: "futex", 230: "clock_nanosleep", 232: "epoll_wait", 233: "epoll_ctl",
         257: "openat", 262: "newfstatat", 271: "ppoll", 281: "epoll_pwait", 288: "accept4", 435: "clone3"}


def _entropy(counts):
    total = sum(counts)
    return -sum(c / total * math.log2(c / total) for c in counts if c) if total else 0.0


def window_features(w, neighbour=None):
    seconds, cpu = w["at"], w["usage"] / 1e6
    cores = cpu / seconds
    by_call, by_process, busy, busy_threads = {}, {}, {}, {}
    for key, n in w["calls"].items():
        process, call = map(int, key.split(","))
        by_call[call] = by_call.get(call, 0) + n
        by_process[process] = by_process.get(process, 0) + n
    for key, n in w["cpu"].items():
        process, thread = key.split(",")
        busy[int(process)] = busy.get(int(process), 0) + n
        busy_threads.setdefault(int(process), {})[thread] = n
    calls, samples = sum(by_call.values()), sum(busy.values())
    top = max(busy, key=busy.get) if busy else None
    top_cpu = cpu * busy[top] / samples if busy else 0.0
    pairs = w["pairs"]
    pair_total = sum(pairs.values())
    f = {
        "cpu_of_limit": cores / w["limit"] if w["limit"] else cores,
        "throttled": w["throttled"] / 1e6 / seconds,
        "user_share": w["user"] / max(1, w["usage"]),
        "calls_per_s": math.log1p(calls / seconds),
        "calls_per_cpu_s": math.log1p(calls / max(cpu, 1e-3)),
        "call_entropy": _entropy(by_call.values()),
        "pair_entropy": _entropy(pairs.values()),
        "same_pair_share": sum(n for p, n in pairs.items() if len(set(p.split(","))) == 1) / max(1, pair_total),
        "top_pair_share": max(pairs.values(), default=0) / max(1, pair_total),
        "rx_per_cpu_s": math.log1p(w["rx"] / max(cpu, 1e-3)),
        "tx_per_cpu_s": math.log1p(w["tx"] / max(cpu, 1e-3)),
        "processes": math.log1p(w["processes"]), "threads": math.log1p(w["threads"]),
        "active_processes": math.log1p(len(by_process)),
        # the process that uses the most CPU, on its own: a miner hidden beside a service shows here
        "top_cpu_share": busy[top] / samples if busy else 0.0,
        "top_calls_per_cpu_s": math.log1p(by_process.get(top, 0) / max(top_cpu, 1e-3)),
        "top_busy_threads": math.log1p(sum(n * 20 >= busy[top] for n in busy_threads[top].values())) if busy else 0.0,
        "cpu_change": abs(cores - neighbour["usage"] / 1e6 / neighbour["at"]) / max(cores, 1e-3) if neighbour else 0.0,
    }
    for number, name in CALLS.items():
        f[f"share_{name}"] = by_call.get(number, 0) / max(1, calls)
    f["share_other"] = 1 - sum(f[f"share_{name}"] for name in CALLS.values()) if calls else 0.0
    return f


def run_features(windows):
    """One feature dict per window. Steadiness compares a window with the one before it."""
    return [window_features(w, windows[i - 1] if i else (windows[1] if len(windows) > 1 else None))
            for i, w in enumerate(windows)]


NAMES = sorted(window_features({"at": 10, "usage": 1, "user": 1, "system": 0, "throttled": 0, "rx": 0, "tx": 0, "limit": 1,
                                "processes": 1, "threads": 1, "calls": {}, "pairs": {}, "cpu": {}}))


def vector(features):
    return [float(features[name]) for name in NAMES]
