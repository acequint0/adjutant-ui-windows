#!/usr/bin/env python3
"""Smoke-test Windows ConPTY: spawn cmd, read a marker from the stream."""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from conpty import ConPTY  # noqa: E402

MARKER = "ADJUTANT-PTY-OK"


def test_echo() -> None:
    chunks: list[bytes] = []
    done = {"v": False}

    def on_data(chunk: bytes | None) -> None:
        if chunk is None:
            done["v"] = True
            return
        chunks.append(chunk)

    pty = ConPTY()
    pty.spawn(
        ["cmd.exe", "/c", "echo " + MARKER],
        cwd=str(Path.home()),
        cols=80,
        rows=24,
    )
    pty.start_reader(on_data)
    deadline = time.time() + 8
    blob = b""
    while time.time() < deadline:
        blob = b"".join(chunks)
        if MARKER.encode() in blob or done["v"]:
            break
        time.sleep(0.05)
    pty.close()
    text = blob.decode("utf-8", "replace")
    assert MARKER in text, f"marker missing in {text!r}"


if __name__ == "__main__":
    test_echo()
    print("ok test_echo")
    print("all passed")
