"""A pretend mining pool: hands out random jobs and accepts every answer. Nothing it gives out is
part of any real coin, so the work is worthless. It exists to make the miner's network use realistic."""
import json
import os
import random
import socketserver
import threading


def job():
    # difficulty 50 to 400: an answer every few seconds to a minute at the lab's slow speed
    target = (0xFFFFFFFF // random.randint(50, 400)).to_bytes(4, "little").hex()
    blob = "1010" + os.urandom(74).hex()  # block version 16, then random bytes
    return {"blob": blob, "job_id": os.urandom(8).hex(), "target": target, "algo": "rx/0",
            "height": 3000000, "seed_hash": "11" * 32}


class Miner(socketserver.StreamRequestHandler):
    def send(self, message):
        with self.lock:
            self.wfile.write((json.dumps({"jsonrpc": "2.0", **message}) + "\n").encode())

    def new_jobs(self):
        while not self.over.wait(random.uniform(10, 40)):
            try:
                self.send({"method": "job", "params": job()})
            except OSError:
                return

    def handle(self):
        self.lock, self.over = threading.Lock(), threading.Event()
        threading.Thread(target=self.new_jobs, daemon=True).start()
        try:
            for line in self.rfile:
                request = json.loads(line)
                method, result = request.get("method"), {"status": "OK"}
                if method == "login":
                    result = {"id": "lab", "job": job(), "status": "OK"}
                elif method == "submit":
                    print("share accepted", flush=True)
                elif method == "keepalived":
                    result = {"status": "KEEPALIVED"}
                self.send({"id": request.get("id"), "error": None, "result": result})
        except (OSError, ValueError):
            pass
        finally:
            self.over.set()


class Pool(socketserver.ThreadingTCPServer):
    allow_reuse_address = daemon_threads = True


if __name__ == "__main__":
    Pool(("0.0.0.0", 443), Miner).serve_forever()
