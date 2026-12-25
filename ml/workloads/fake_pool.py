"""A pretend mining pool: hands out random jobs and accepts every answer. Nothing it gives out is
part of any real coin, so the work is worthless. It exists to make the miner's network use realistic."""
import json
import os
import random
import socketserver
import threading
import time


def job():
    # difficulty 50 to 400: an answer every few seconds to a minute at the lab's slow speed
    target = (0xFFFFFFFF // random.randint(50, 400)).to_bytes(4, "little").hex()
    blob = "1010" + os.urandom(74).hex()  # block version 16, then random bytes
    return {"blob": blob, "job_id": os.urandom(8).hex(), "target": target, "algo": "rx/0",
            "height": 3000000, "seed_hash": "11" * 32}


def bitcoin_job():
    """The same for miners that speak the older Bitcoin dialect."""
    return [os.urandom(4).hex(), os.urandom(32).hex(), "01000000010000" + os.urandom(40).hex(), os.urandom(50).hex(),
            [os.urandom(32).hex() for _ in range(8)], "20000000", "1d00ffff", f"{int(time.time()):08x}", True]


class Miner(socketserver.StreamRequestHandler):
    def send(self, message):
        with self.lock:
            self.wfile.write((json.dumps({"jsonrpc": "2.0", **message}) + "\n").encode())

    def new_jobs(self):
        while not self.over.wait(random.uniform(10, 40)):
            try:
                self.send({"id": None, "method": "mining.notify", "params": bitcoin_job()} if self.bitcoin
                          else {"method": "job", "params": job()})
            except OSError:
                return

    def handle(self):
        self.lock, self.over, self.bitcoin = threading.Lock(), threading.Event(), False
        threading.Thread(target=self.new_jobs, daemon=True).start()
        try:
            for line in self.rfile:
                request = json.loads(line)
                method, result = request.get("method"), {"status": "OK"}
                if method == "login":
                    result = {"id": "lab", "job": job(), "status": "OK"}
                elif method == "submit":
                    print("share accepted", self.client_address[0], flush=True)
                elif method == "keepalived":
                    result = {"status": "KEEPALIVED"}
                elif method == "mining.subscribe":
                    self.bitcoin, result = True, [[["mining.notify", "lab"]], os.urandom(4).hex(), 4]
                elif str(method).startswith("mining."):
                    result = True
                    if method == "mining.submit":
                        print("share accepted", self.client_address[0], flush=True)
                self.send({"id": request.get("id"), "error": None, "result": result})
                if method == "mining.authorize":  # the user name carries the difficulty
                    self.send({"id": None, "method": "mining.set_difficulty", "params": [float(request["params"][0])]})
                    self.send({"id": None, "method": "mining.notify", "params": bitcoin_job()})
        except (OSError, ValueError):
            pass
        finally:
            self.over.set()


class Pool(socketserver.ThreadingTCPServer):
    allow_reuse_address = daemon_threads = True


if __name__ == "__main__":
    Pool(("0.0.0.0", 443), Miner).serve_forever()
