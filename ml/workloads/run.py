"""Run one lab workload until the pod is deleted: run.py NAME KEY=VALUE..."""
import hashlib
import http.server
import json
import os
import random
import subprocess
import sys
import threading
import time
import urllib.request

ARGS = dict(a.split("=", 1) for a in sys.argv[2:])
THREADS = ARGS.get("threads", "1")
VARIANT = int(ARGS.get("variant", 0))
HOST = ARGS.get("host", "")
RATE = float(ARGS.get("rate", 10))
QUIET = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}


def forever(command, **kwargs):
    while True:
        subprocess.run(command, **kwargs)


# --- miners: real mining work, for the fake pool or for nobody
def xmrig():
    where = (["-o", f"{HOST}:443", "-u", "lab", "--keepalive"] if HOST else ["--bench=1M"])
    return ["xmrig", "--randomx-mode=light", "--no-huge-pages", "--randomx-wrmsr=-1", "--randomx-no-rdmsr",
            "--donate-level=1", "--no-color", "-a", "rx/0", "-t", THREADS, *where]


def miner():
    slow = float(ARGS.get("slow", 0))  # percent of one CPU, applied after the slow start-up phase
    process = subprocess.Popen(xmrig())
    if slow:
        time.sleep(25)
        subprocess.Popen(["cpulimit", "-p", str(process.pid), "-l", str(max(1, round(slow)))], **QUIET)
    process.wait()


def other_miner():
    algorithm = ["yespower", "sha256d", "lyra2z", "x11"][VARIANT % 4]
    forever(["cpuminer", "-a", algorithm, "--benchmark", "-t", THREADS])


# --- services, and the clients that keep them busy
class Api(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        rows = [{"id": i, "score": random.random()} for i in range(200)]
        body = json.dumps(sorted(rows, key=lambda r: r["score"])).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def api():
    http.server.ThreadingHTTPServer(("0.0.0.0", 8080), Api).serve_forever()


def mixed():
    threading.Thread(target=api, daemon=True).start()
    miner()


def http_load():
    while True:
        try:
            urllib.request.urlopen(f"http://{HOST}/", timeout=5).read()
        except OSError:
            time.sleep(0.5)
        time.sleep(random.expovariate(RATE))


def idle():
    while True:
        time.sleep([1, 5, 30][VARIANT % 3])


# --- innocent programs that use all the CPU they get
def video():
    codec = [["libx264", "-preset", "veryfast"], ["libx264", "-preset", "medium"], ["mpeg4"], ["libvpx"]][VARIANT % 4]
    source = ["testsrc2=s=640x360:r=30", "mandelbrot=s=640x360:r=30"][VARIANT % 2]
    out = [["-f", "null", "-"], ["-f", "matroska", "-y", "/tmp/out.mkv"]][VARIANT // 2 % 2]
    forever(["ffmpeg", "-v", "quiet", "-f", "lavfi", "-i", source, "-t", "60", "-threads", THREADS, "-c:v", *codec, *out],
            stdin=subprocess.DEVNULL)


def sample_file(megabytes):
    words = [os.urandom(random.randint(2, 9)).hex() for _ in range(5000)]
    with open("/tmp/data", "w") as f:
        while f.tell() < megabytes * 1_000_000:
            f.write(" ".join(random.choices(words, k=2000)) + "\n")


def compress():
    sample_file(20)
    tool = [["zstd", "-9", f"-T{THREADS}"], ["gzip", "-6"], ["xz", "-3", f"-T{THREADS}"], ["zstd", "-19"]][VARIANT % 4]
    out = ["/dev/null", "/tmp/out"][VARIANT // 2 % 2]
    while True:
        with open("/tmp/data", "rb") as i, open(out, "wb") as o:
            subprocess.run(tool + ["-c"], stdin=i, stdout=o, stderr=subprocess.DEVNULL)


def compile_code():
    for n in range(30):
        lines = [f"double f{n}_{i}(double x) {{ double s = {i}; for (int j = 0; j < {i % 9 + 3}; j++) s = s * x + j; return s; }}"
                 for i in range(random.randint(20, 150))]
        open(f"/tmp/s{n}.c", "w").write("#include <stdio.h>\n#include <math.h>\n" + "\n".join(lines))
    while True:
        for n in range(30):
            subprocess.run(["gcc", ["-O0", "-O2", "-O3"][VARIANT % 3], "-c", f"/tmp/s{n}.c", "-o", f"/tmp/s{n}.o"])


def science():
    import numpy as np
    rng = np.random.default_rng()
    if VARIANT % 3 == 0:
        a = rng.random((400, 400))
        while True:
            a = a @ a
            a /= a.max()
    if VARIANT % 3 == 1:  # Monte Carlo
        while True:
            (rng.random((200_000, 2)) ** 2).sum(axis=1).mean()
    n, found = 3, 0      # prime search in plain Python
    while True:
        found += all(n % d for d in range(3, int(n ** 0.5) + 1, 2))
        n += 2


def training():
    import numpy as np
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.linear_model import SGDClassifier
    from sklearn.neural_network import MLPClassifier
    x = np.random.default_rng().random((4000, 30))
    y = (x[:, 0] + x[:, 1] > 1).astype(int)
    while True:
        [RandomForestClassifier(50, n_jobs=int(THREADS)), MLPClassifier((64,), max_iter=30), SGDClassifier()][VARIANT % 3].fit(x, y)


def hashing():
    if VARIANT % 4 == 0:  # file checksums
        sample_file(30)
        forever(["sha256sum", "/tmp/data"], stdout=subprocess.DEVNULL)
    if VARIANT % 4 == 1:  # one program hashing a stream in memory
        block = os.urandom(65536)
        while True:
            hashlib.sha512(block).digest()

    def passwords():  # memory-hard, so the closest honest relative of RandomX
        while True:
            if VARIANT % 4 == 2:
                hashlib.scrypt(b"password", salt=os.urandom(16), n=16384, r=8, p=1)
            else:
                hashlib.pbkdf2_hmac("sha256", b"password", os.urandom(16), 200_000)
    for _ in range(int(THREADS) - 1):
        threading.Thread(target=passwords, daemon=True).start()
    passwords()


def pool():
    os.execvp("python", ["python", "-u", "fake_pool.py"])


if __name__ == "__main__":
    os.environ.setdefault("OPENBLAS_NUM_THREADS", THREADS)
    {"miner": miner, "other-miner": other_miner, "mixed": mixed, "api": api, "http-load": http_load, "idle": idle,
     "video": video, "compress": compress, "compile": compile_code, "science": science, "training": training,
     "hashing": hashing, "pool": pool}[sys.argv[1]]()
