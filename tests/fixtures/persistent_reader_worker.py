"""Local-only fixture: real HTTP keep-alive plus controlled worker/protocol failures."""

import json
import os
import signal
import socket
import socketserver
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httplib2

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from contacts_cli.read_worker import ReadSession  # noqa: E402


class Server(ThreadingHTTPServer):
    accepted = 0
    daemon_threads = True

    def server_bind(self):
        # HTTPServer.server_bind performs reverse DNS, unrelated to this loopback fixture.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def get_request(self):
        result = super().get_request()
        self.accepted += 1
        return result


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/slow-body":
            self.send_response(200)
            self.send_header("Content-Length", "100")
            self.end_headers()
            self.wfile.write(b"{")
            self.wfile.flush()
            self.server.ready.set()
            time.sleep(60)
            return
        body = json.dumps(
            {
                "connections": self.server.accepted,
                "authorization": self.headers.get("Authorization"),
                "pid": os.getpid(),
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main():
    if sys.argv[1:] == ["--no-input"]:
        time.sleep(60)
        return

    server = Server(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    session = ReadSession(lambda **kwargs: httplib2.Http(proxy_info=None, **kwargs))
    pending = None

    def perform(payload, mode):
        return session.perform(
            {
                "action": "read",
                "method": payload.get("method", "GET"),
                "headers": {},
                "credentials": {
                    "token": payload.get("token", "synthetic"),
                    "expiry": "2035-01-01T00:00:00Z",
                    "refresh_token": "synthetic",
                    "token_uri": "https://example.invalid/token",
                    "client_id": "synthetic",
                    "client_secret": "synthetic",
                },
                "timeout": payload["timeout"],
                "uri": f"http://127.0.0.1:{server.server_port}/" + mode,
            }
        )

    try:
        for line in sys.stdin:
            packet = json.loads(line)
            payload = packet["payload"]
            mode = payload.get("mode", "success")
            if mode == "prepare":
                target = payload["target"]
                ready = threading.Event()
                server.ready = ready
                if target == "stubborn":
                    signal.signal(signal.SIGTERM, signal.SIG_IGN)
                if target == "dns":
                    session.close()

                    def stalled_dns(*args, _ready=ready, **kwargs):
                        _ready.set()
                        time.sleep(60)

                    socket.getaddrinfo = stalled_dns
                failures = []

                def blocking_operation(
                    target=target, payload=payload, ready=ready, failures=failures
                ):
                    try:
                        if target in {"dns", "slow-body"}:
                            perform({**payload, "timeout": 60}, target)
                        else:
                            ready.set()
                            time.sleep(60)
                    except Exception as exc:
                        failures.append(type(exc).__name__)

                if target not in {"stall", "stubborn", "dns", "slow-body", "partial"}:
                    raise ValueError("unsupported preparation target")
                pending = threading.Thread(target=blocking_operation, daemon=True)
                pending.start()
                if not ready.wait(3):
                    raise RuntimeError(f"fixture never reached {target}: {failures}")
                result = {"ready": target}
            elif mode == "run-prepared":
                if pending is None:
                    raise RuntimeError("fixture was not prepared")
                if payload.get("partial"):
                    sys.stdout.write('{"id":')
                    sys.stdout.flush()
                pending.join()
                raise RuntimeError("prepared operation unexpectedly finished")
            else:
                if mode == "stall":
                    time.sleep(60)
                if mode == "crash":
                    os._exit(7)
                if mode == "malformed":
                    print("not json", flush=True)
                    continue
                if mode == "stderr":
                    sys.stderr.write("x" * 200000)
                    sys.stderr.flush()
                if mode == "delay":
                    time.sleep(0.15)
                try:
                    result = perform(payload, mode)
                except Exception as exc:
                    print(json.dumps({"id": packet["id"], "error": type(exc).__name__}), flush=True)
                    continue
            reply = {"id": packet["id"] + (1 if mode == "wrong-id" else 0), "result": result}
            print(json.dumps(reply), flush=True)
    finally:
        session.close()
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
