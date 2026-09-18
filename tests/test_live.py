#!/usr/bin/env python3
"""Live HTTP + WebSocket + ConPTY smoke test against a throwaway server."""
from __future__ import annotations

import json
import os
import socket
import struct
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import server as mod  # noqa: E402


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _ws_handshake(sock: socket.socket, host: str, path: str) -> None:
    key = "dGhlIHNhbXBsZSBub25jZQ=="
    req = (
        f"GET {path} HTTP/1.1\r\n"
        f"Host: {host}\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {key}\r\n"
        "Sec-WebSocket-Version: 13\r\n"
        "\r\n"
    )
    sock.sendall(req.encode("ascii"))
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = sock.recv(4096)
        if not chunk:
            raise RuntimeError("ws handshake closed")
        buf += chunk
    if b"101" not in buf.split(b"\r\n", 1)[0]:
        raise RuntimeError(f"ws handshake failed: {buf[:200]!r}")


def _mask(payload: bytes) -> bytes:
    mask = b"\x01\x02\x03\x04"
    body = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    header = bytearray()
    header.append(0x81)
    header.append(0x80 | len(payload))
    header.extend(mask)
    return bytes(header) + body


def _read_some(sock: socket.socket, timeout: float) -> bytes:
    sock.settimeout(0.35)
    out = b""
    end = time.time() + timeout
    while time.time() < end:
        try:
            chunk = sock.recv(65536)
        except socket.timeout:
            if out:
                continue
            continue
        if not chunk:
            break
        out += chunk
    return out


def test_live() -> None:
    port = _free_port()
    env = os.environ.copy()
    env["ADJUTANT_STATE_DIR"] = str(ROOT / "tests" / ".state-live")
    Path(env["ADJUTANT_STATE_DIR"]).mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "server.py"), "--serve", "--bind", "127.0.0.1", "--port", str(port)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        env=env,
    )
    try:
        deadline = time.time() + 8
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=0.5) as resp:
                    if resp.status == 200:
                        break
            except Exception:
                time.sleep(0.1)
        else:
            raise RuntimeError("server did not come up")

        state = json.loads((Path(env["ADJUTANT_STATE_DIR"]) / "server.json").read_text(encoding="utf-8"))
        sess = mod.post_session(state, str(ROOT), mod.default_shell(), "SHELL")
        sid = sess["id"]

        sock = socket.create_connection(("127.0.0.1", port), timeout=5)
        _ws_handshake(sock, f"127.0.0.1:{port}", f"/ws/{sid}")
        sock.sendall(_mask(json.dumps({"type": "resize", "cols": 80, "rows": 24}).encode()))
        boot = _read_some(sock, 6.0)
        sock.sendall(_mask(b"echo ADJUTANT-LIVE-OK\r"))
        blob = boot + _read_some(sock, 6.0)
        sock.close()
        assert b"ADJUTANT-LIVE-OK" in blob or b"ADJUTANT-LIVE-OK" in blob.replace(b"\x1b", b""), blob[:400]
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    test_live()
    print("ok test_live")
    print("all passed")
