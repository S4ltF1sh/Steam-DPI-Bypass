#!/usr/bin/env python3
"""Cross-platform smoke test for the Python and Kotlin proxy engines.

Starts the proxy on a free local port and checks, without needing Internet access:

* the PAC endpoints (``/proxy.pac``, ``/wpad.dat``, ``HEAD``),
* HTTPS ``CONNECT`` tunnelling, including that the first TLS record is split,
* plain HTTP forwarding,
* error handling (unknown path, unresolvable host).

Pass ``--online`` to also fetch https://store.steampowered.com/ through the proxy, once
normally and once with the engine's system DNS "poisoned" to return ``127.0.0.1`` for
Steam (like the default FPT router DNS), which must be bypassed via DNS-over-HTTPS.

Usage::

    python tests/smoke_test.py --engine python
    python tests/smoke_test.py --engine kotlin --online
"""

import argparse
import http.server
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
IS_WINDOWS = os.name == "nt"

# Large delay so the receiving side reliably observes the split as two reads.
SPLIT_OFFSET = 2
SPLIT_DELAY_S = 0.3
FAKE_CLIENT_HELLO = b"\x16\x03\x01" + bytes(range(256)) * 2

STEAM_HOST = "store.steampowered.com"

# Runs python/dpi_proxy.py with socket.getaddrinfo answering 127.0.0.1 for the hosts
# in $SMOKE_POISON_HOSTS, mimicking a sinkholing ISP resolver.
POISONED_PYTHON_LAUNCHER = """
import os, runpy, socket, sys
poison = set(os.environ["SMOKE_POISON_HOSTS"].split(","))
real_getaddrinfo = socket.getaddrinfo
def fake_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    name = host.decode() if isinstance(host, bytes) else host
    if name in poison:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port or 0))]
    return real_getaddrinfo(host, port, family, type, proto, flags)
socket.getaddrinfo = fake_getaddrinfo
script = sys.argv[1]
sys.argv = sys.argv[1:]
sys.path.insert(0, os.path.dirname(script))
runpy.run_path(script, run_name="__main__")
"""


# --------------------------------------------------------------------------- helpers


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def recv_until_close(sock: socket.socket) -> bytes:
    chunks = []
    while True:
        data = sock.recv(65536)
        if not data:
            return b"".join(chunks)
        chunks.append(data)


def recv_headers(sock: socket.socket) -> bytes:
    buf = b""
    while b"\r\n\r\n" not in buf:
        data = sock.recv(1)
        if not data:
            break
        buf += data
    return buf


def recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        data = sock.recv(n - len(buf))
        if not data:
            break
        buf += data
    return buf


def raw_request(port: int, payload: bytes, timeout: float = 15.0) -> bytes:
    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as s:
        s.sendall(payload)
        return recv_until_close(s)


class RecordingEchoServer:
    """TCP server that records each recv() chunk of a connection and echoes it."""

    def __init__(self) -> None:
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen()
        self.port = self.sock.getsockname()[1]
        self.chunks: List[bytes] = []
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            self.chunks = []
            with conn:
                while True:
                    data = conn.recv(65536)
                    if not data:
                        break
                    self.chunks.append(data)
                    conn.sendall(data)

    def close(self) -> None:
        self.sock.close()


class HelloHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 (stdlib naming)
        body = f"hello from {self.path}".encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args) -> None:  # silence
        pass


# --------------------------------------------------------------------------- engine


def engine_command(engine: str, port: int, poisoned: bool = False) -> List[str]:
    args = [
        "--port",
        str(port),
        "--domains",
        str(ROOT / "domains.txt"),
        "--split-offset",
        str(SPLIT_OFFSET),
        "--split-delay",
        str(SPLIT_DELAY_S),
        "-v",
    ]
    if engine == "python":
        script = str(ROOT / "python" / "dpi_proxy.py")
        if poisoned:
            return [sys.executable, "-c", POISONED_PYTHON_LAUNCHER, script, *args]
        return [sys.executable, script, *args]

    script = str(ROOT / "kotlin" / "dpi_proxy.main.kts")
    kotlin = shutil.which("kotlin")
    if kotlin:
        return [kotlin, script, *args]
    kotlinc = shutil.which("kotlinc")
    if kotlinc:
        return [kotlinc, "-script", script, "--", *args]
    sys.exit("[ERR] Neither 'kotlin' nor 'kotlinc' found on PATH.")


def poisoned_env(engine: str, workdir: Path) -> Dict[str, str]:
    """Env making the engine's system resolver return 127.0.0.1 for Steam."""
    env = dict(os.environ)
    if engine == "python":
        env["SMOKE_POISON_HOSTS"] = STEAM_HOST
    else:
        # JDK 9+: resolve names from this file only (unknown names fail to resolve).
        hosts = workdir / "hosts"
        hosts.write_text(f"127.0.0.1 {STEAM_HOST}\n", encoding="ascii")
        java_opts = f"-Djdk.net.hosts.file={hosts}"
        env["JAVA_OPTS"] = f"{env.get('JAVA_OPTS', '')} {java_opts}".strip()
    return env


def start_engine(
    cmd: List[str], env: Optional[Dict[str, str]] = None
) -> subprocess.Popen:
    kwargs = {"env": env}
    if IS_WINDOWS:
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    return subprocess.Popen(cmd, cwd=ROOT, **kwargs)


def stop_engine(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    # Kill the whole tree: `kotlin` / `kotlinc` are wrappers around a java child.
    if IS_WINDOWS:
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    else:
        os.killpg(proc.pid, signal.SIGTERM)
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


def wait_for_port(proc: subprocess.Popen, port: int, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            sys.exit(f"[ERR] Proxy exited early with code {proc.returncode}.")
        try:
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
            return
        except OSError:
            time.sleep(0.5)
    sys.exit(f"[ERR] Proxy did not listen on port {port} within {timeout:.0f}s.")


# --------------------------------------------------------------------------- checks


def check_pac_get(port: int) -> None:
    resp = raw_request(port, b"GET /proxy.pac HTTP/1.1\r\nHost: x\r\n\r\n")
    head, _, body = resp.partition(b"\r\n\r\n")
    assert head.startswith(b"HTTP/1.1 200"), head
    assert b"application/x-ns-proxy-autoconfig" in head, head
    assert b"FindProxyForURL" in body, body[:200]
    assert b"steampowered.com" in body, body[:200]
    assert f"PROXY 127.0.0.1:{port}".encode() in body, body[:400]


def check_pac_head(port: int) -> None:
    resp = raw_request(port, b"HEAD /proxy.pac HTTP/1.1\r\nHost: x\r\n\r\n")
    head, _, body = resp.partition(b"\r\n\r\n")
    assert head.startswith(b"HTTP/1.1 200"), head
    assert b"Content-Length:" in head, head
    assert body == b"", body[:200]


def check_wpad(port: int) -> None:
    resp = raw_request(port, b"GET /wpad.dat HTTP/1.1\r\nHost: x\r\n\r\n")
    assert resp.startswith(b"HTTP/1.1 200"), resp[:200]


def check_unknown_path(port: int) -> None:
    resp = raw_request(port, b"GET /nope HTTP/1.1\r\nHost: x\r\n\r\n")
    assert resp.startswith(b"HTTP/1.1 404"), resp[:200]


def _connect_tunnel(port: int, target_port: int) -> socket.socket:
    s = socket.create_connection(("127.0.0.1", port), timeout=15)
    s.sendall(
        f"CONNECT 127.0.0.1:{target_port} HTTP/1.1\r\n"
        f"Host: 127.0.0.1:{target_port}\r\n\r\n".encode()
    )
    head = recv_headers(s)
    assert head.startswith(b"HTTP/1.1 200"), head
    return s


def check_connect_splits_tls(port: int) -> None:
    echo = RecordingEchoServer()
    try:
        with _connect_tunnel(port, echo.port) as s:
            s.sendall(FAKE_CLIENT_HELLO)
            echoed = recv_exact(s, len(FAKE_CLIENT_HELLO))
        assert echoed == FAKE_CLIENT_HELLO, "tunnel corrupted the payload"
        first = echo.chunks[0] if echo.chunks else b""
        assert len(first) == SPLIT_OFFSET, (
            f"expected first segment of {SPLIT_OFFSET} bytes, got {len(first)} "
            f"(chunks: {[len(c) for c in echo.chunks]})"
        )
    finally:
        echo.close()


def check_connect_passthrough_non_tls(port: int) -> None:
    echo = RecordingEchoServer()
    payload = b"NOT-TLS " * 32
    try:
        with _connect_tunnel(port, echo.port) as s:
            s.sendall(payload)
            echoed = recv_exact(s, len(payload))
        assert echoed == payload, "tunnel corrupted the payload"
        assert len(echo.chunks[0]) == len(payload), [len(c) for c in echo.chunks]
    finally:
        echo.close()


def check_connect_bad_host(port: int) -> None:
    resp = raw_request(
        port, b"CONNECT does-not-exist.invalid:443 HTTP/1.1\r\nHost: x\r\n\r\n"
    )
    assert resp.startswith(b"HTTP/1.1 502"), resp[:200]


def check_plain_http(port: int) -> None:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), HelloHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    target = server.server_address[1]
    try:
        resp = raw_request(
            port,
            f"GET http://127.0.0.1:{target}/abc HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{target}\r\nConnection: close\r\n\r\n".encode(),
        )
        assert resp.startswith(b"HTTP/1."), resp[:200]
        assert b" 200 " in resp.split(b"\r\n", 1)[0], resp[:200]
        assert resp.endswith(b"hello from /abc"), resp[-200:]
    finally:
        server.shutdown()
        server.server_close()


def check_online_steam(port: int) -> None:
    proxy = f"http://127.0.0.1:{port}"
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": proxy, "https": proxy})
    )
    req = urllib.request.Request(
        f"https://{STEAM_HOST}/", headers={"User-Agent": "smoke-test"}
    )
    with opener.open(req, timeout=20) as resp:
        assert resp.status == 200, resp.status


# --------------------------------------------------------------------------- main


def run_checks(port: int, online: bool) -> int:
    checks: List[Tuple[str, Callable[[int], None]]] = [
        ("PAC GET /proxy.pac", check_pac_get),
        ("PAC HEAD /proxy.pac", check_pac_head),
        ("PAC GET /wpad.dat", check_wpad),
        ("404 on unknown path", check_unknown_path),
        ("CONNECT splits TLS ClientHello", check_connect_splits_tls),
        ("CONNECT passes non-TLS unchanged", check_connect_passthrough_non_tls),
        ("CONNECT bad host -> 502", check_connect_bad_host),
        ("Plain HTTP forwarding", check_plain_http),
    ]
    if online:
        checks.append(("Online: store.steampowered.com", check_online_steam))

    failures = 0
    for name, fn in checks:
        try:
            fn(port)
            print(f"[PASS] {name}", flush=True)
        except Exception as exc:  # noqa: BLE001 (report every failure)
            failures += 1
            print(f"[FAIL] {name}: {type(exc).__name__}: {exc}", flush=True)
    return failures


def run_poisoned_dns_check(engine: str, startup_timeout: float) -> int:
    """Start a second engine whose system DNS sinkholes Steam; it must use DoH."""
    name = f"Online: {STEAM_HOST} with poisoned system DNS (DoH fallback)"
    port = free_port()
    with tempfile.TemporaryDirectory() as tmp:
        cmd = engine_command(engine, port, poisoned=True)
        proc = start_engine(cmd, poisoned_env(engine, Path(tmp)))
        try:
            wait_for_port(proc, port, startup_timeout)
            check_online_steam(port)
            print(f"[PASS] {name}", flush=True)
            return 0
        except Exception as exc:  # noqa: BLE001
            print(f"[FAIL] {name}: {type(exc).__name__}: {exc}", flush=True)
            return 1
        finally:
            stop_engine(proc)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--engine", choices=("python", "kotlin"), default="python")
    parser.add_argument("--online", action="store_true", help="Also test real Steam")
    parser.add_argument(
        "--startup-timeout",
        type=float,
        default=240.0,
        help="Seconds to wait for the proxy to listen (Kotlin compiles on first run)",
    )
    opts = parser.parse_args(argv)

    port = free_port()
    cmd = engine_command(opts.engine, port)
    print(f"[INFO] Starting {opts.engine} engine: {' '.join(cmd)}", flush=True)
    proc = start_engine(cmd)
    try:
        wait_for_port(proc, port, opts.startup_timeout)
        failures = run_checks(port, opts.online)
    finally:
        stop_engine(proc)

    if opts.online:
        failures += run_poisoned_dns_check(opts.engine, opts.startup_timeout)

    status = "OK" if failures == 0 else f"{failures} check(s) failed"
    print(f"[{'OK' if failures == 0 else 'ERR'}] {opts.engine}: {status}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
