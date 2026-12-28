"""A stand-in for a UniFi console, for tests: HTTPS on this computer with made-up answers.

The certificate is made for the test with openssl and deleted with it; the connectors reach it with their own
"don't check the certificate" setting, which a console's self-signed certificate needs anyway.
"""
import json
import os
import shutil
import ssl
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PASSWORD = "made-up-Pass-7731"
USER = "network-agent"


def openssl():
    found = shutil.which("openssl")
    if found:
        return found
    git = shutil.which("git")  # on Windows, Git brings one
    for base in [Path(git).resolve().parents[1]] if git else []:
        for candidate in (base / "usr" / "bin" / "openssl.exe", base / "mingw64" / "bin" / "openssl.exe"):
            if candidate.is_file():
                return str(candidate)
    raise RuntimeError("the stand-in needs openssl to make its certificate")


def certificate(folder):
    cert, key = os.path.join(folder, "cert.pem"), os.path.join(folder, "key.pem")
    config = os.path.join(folder, "openssl.cnf")
    Path(config).write_text("[req]\ndistinguished_name=dn\nprompt=no\n[dn]\nCN=stand-in\n", encoding="ascii")
    done = subprocess.run([openssl(), "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-config", config,
                           "-keyout", key, "-out", cert], capture_output=True, text=True, env=dict(os.environ, OPENSSL_CONF=config))
    if done.returncode:
        raise RuntimeError("openssl failed: " + done.stderr[-300:])
    return cert, key


def start(routes, password=PASSWORD):
    """routes: {path without query: dict or list (JSON) | (content type, text) | callable(method, body) -> one of these}.
    Returns (host, port, stop, state). state: "logins" (sign-in tries), "calls" [(method, path)], "password" (what is
    accepted now)."""
    state = {"logins": 0, "calls": [], "password": password}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, status, ctype, data, extra=()):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            for key, value in extra:
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(data)

        def _answer(self):
            path = self.path.split("?")[0]
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            state["calls"].append((self.command, path))
            if path in ("/api/auth/login", "/api/login"):
                state["logins"] += 1
                if json.loads(body or b"{}").get("password") == state["password"]:
                    return self._send(200, "application/json", b"{}", [("Set-Cookie", "TOKEN=abc; path=/"), ("x-csrf-token", "made-up")])
                return self._send(401, "application/json", b"{}")
            if path == "/api/system" and "TOKEN=abc" not in self.headers.get("Cookie", ""):
                return self._send(200, "application/json", b"{}")  # what a console shows without a sign-in
            if "TOKEN=abc" not in self.headers.get("Cookie", ""):
                return self._send(401, "application/json", b"{}")
            answer = routes.get(path)
            if callable(answer):
                answer = answer(self.command, json.loads(body) if body else None)
            if answer is None:
                return self._send(404, "application/json", b"{}")
            if isinstance(answer, tuple):
                return self._send(200, answer[0], answer[1].encode("utf-8"))
            self._send(200, "application/json", json.dumps(answer).encode("utf-8"))

        do_GET = do_POST = do_PUT = do_PATCH = _answer

    temp = tempfile.TemporaryDirectory(prefix="standin-", ignore_cleanup_errors=True)
    cert, key = certificate(temp.name)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)

    class Server(ThreadingHTTPServer):
        daemon_threads = True

        def handle_error(self, request, client_address):
            pass  # a client that only looked and left

    server = Server(("127.0.0.1", 0), Handler)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def stop():
        server.shutdown()
        server.server_close()
        temp.cleanup()

    return "127.0.0.1", server.server_address[1], stop, state
