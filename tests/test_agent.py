#!/usr/bin/env python3
"""Coding-agent picker: freebuff install on first Adjutant FB use, then PTY switch."""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import server as mod  # noqa: E402


def _ui_text() -> tuple[str, str, str]:
    html = (ROOT / "www" / "index.html").read_text(encoding="utf-8")
    css = (ROOT / "www" / "app.css").read_text(encoding="utf-8")
    js = (ROOT / "www" / "app.js").read_text(encoding="utf-8")
    return html, css, js


def test_ui_offers_both_agents() -> None:
    html, css, js = _ui_text()
    assert 'id="btn-agent"' in html
    assert "Coding agent" in html
    assert "Grok (adjutant)" in html
    assert "Adjutant FB" in html
    assert 'data-provider="grok"' in html
    assert 'data-provider="freebuff"' in html
    assert "html.fb" in css
    assert "#3d8bff" in css
    assert "/api/agent" in js
    assert "/api/session/switch" in js
    assert "TERM_THEME_FB" in js
    assert "npm install -g freebuff" in js
    assert "persist: false" in js


def test_provider_defaults_to_grok() -> None:
    with tempfile.TemporaryDirectory() as td:
        old_state = os.environ.get("ADJUTANT_STATE_DIR")
        os.environ["ADJUTANT_STATE_DIR"] = td
        try:
            assert mod.load_agent_provider() == "grok"
            got = mod.select_provider("claude")
            assert got["ok"] is False
            assert mod.load_agent_provider() == "grok"
        finally:
            if old_state is None:
                os.environ.pop("ADJUTANT_STATE_DIR", None)
            else:
                os.environ["ADJUTANT_STATE_DIR"] = old_state


def test_first_select_installs_freebuff_once() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        script = root / "freebuff.js"
        node = root / "node.exe"
        node.write_text("", encoding="utf-8")
        old = {
            "ADJUTANT_STATE_DIR": os.environ.get("ADJUTANT_STATE_DIR"),
            "ADJUTANT_FREEBUFF": os.environ.get("ADJUTANT_FREEBUFF"),
        }
        os.environ["ADJUTANT_STATE_DIR"] = td
        os.environ.pop("ADJUTANT_FREEBUFF", None)
        mod.reset_agent_cache()
        seen: list[str] = []

        def which(name: str) -> str | None:
            if name in ("node", "node.exe"):
                return str(node)
            if name in ("npm", "npm.cmd"):
                return str(root / "npm.cmd")
            return None

        def run(cmd, **kwargs):
            text = cmd if isinstance(cmd, str) else " ".join(cmd)
            seen.append(text)
            script.write_text("console.log('freebuff')\n", encoding="utf-8")
            os.environ["ADJUTANT_FREEBUFF"] = str(script)
            return subprocess.CompletedProcess(cmd, 0, stdout="added freebuff", stderr="")

        try:
            with mock.patch.object(mod.shutil, "which", side_effect=which):
                with mock.patch.object(mod.subprocess, "run", side_effect=run):
                    first = mod.select_provider("freebuff", False)
                    assert first["ok"] is True, first
                    assert first["already"] is False, first
                    assert mod.load_agent_provider() == "grok"
                    installs = [item for item in seen if "install" in item and "freebuff" in item]
                    assert installs, seen
                    mod.reset_agent_cache()
                    second = mod.select_provider("freebuff", True)
            assert second["ok"] is True, second
            assert second["already"] is True, second
            installs = [item for item in seen if "install" in item and "freebuff" in item]
            assert installs == [installs[0]]
            assert mod.load_agent_provider() == "freebuff"
            argv, mode = mod.build_argv(False, ["--help"])
            assert mode == "FREEBUFF"
            assert argv[0] == str(node)
            assert argv[-1] == "--help"
            status = mod.agent_status()
            assert status["provider"] == "freebuff"
            assert status["freebuffInstalled"] is True
            labels = [row["label"] for row in status["choices"]]
            assert labels == ["Grok (adjutant)", "Adjutant FB"]
        finally:
            mod.reset_agent_cache()
            for key, value in old.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


def test_cmd_shim_uses_node_script() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        shim = root / "freebuff.cmd"
        shim.write_text("@echo off\r\n", encoding="utf-8")
        pkg = root / "node_modules" / "freebuff"
        script = pkg / "bin" / "freebuff.js"
        script.parent.mkdir(parents=True)
        script.write_text("#!/usr/bin/env node\n", encoding="utf-8")
        (pkg / "package.json").write_text(
            json.dumps({"bin": {"freebuff": "bin/freebuff.js"}}),
            encoding="utf-8",
        )
        node = root / "node.exe"
        node.write_text("", encoding="utf-8")
        old = os.environ.get("ADJUTANT_FREEBUFF")
        os.environ.pop("ADJUTANT_FREEBUFF", None)
        mod.reset_agent_cache()

        def which(name: str) -> str | None:
            if name in ("node", "node.exe"):
                return str(node)
            if name == "freebuff":
                return str(shim)
            return None

        try:
            with mock.patch.object(mod.shutil, "which", side_effect=which):
                argv = mod.freebuff_argv()
            assert argv == [str(node), str(script.resolve())]
        finally:
            mod.reset_agent_cache()
            if old is None:
                os.environ.pop("ADJUTANT_FREEBUFF", None)
            else:
                os.environ["ADJUTANT_FREEBUFF"] = old


def test_http_switch_keeps_cwd() -> None:
    node = __import__("shutil").which("node") or __import__("shutil").which("node.exe")
    if not node:
        print("skip test_http_switch_keeps_cwd (node missing)")
        return
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        script = root / "freebuff.js"
        script.write_text("console.log('freebuff')\n", encoding="utf-8")
        project = root / "project"
        project.mkdir()
        old = {
            "ADJUTANT_STATE_DIR": os.environ.get("ADJUTANT_STATE_DIR"),
            "ADJUTANT_FREEBUFF": os.environ.get("ADJUTANT_FREEBUFF"),
        }
        os.environ["ADJUTANT_STATE_DIR"] = td
        os.environ["ADJUTANT_FREEBUFF"] = str(script)
        mod.reset_agent_cache()
        holder: dict = {}

        async def serve() -> None:
            server = mod.ConsoleServer("127.0.0.1", 0, "tok")
            await server.start()
            holder["server"] = server
            holder["port"] = server.port
            await server.serve_forever()

        loop = asyncio.new_event_loop()

        def runner() -> None:
            asyncio.set_event_loop(loop)
            try:
                loop.run_until_complete(serve())
            except asyncio.CancelledError:
                pass

        thread = threading.Thread(target=runner, daemon=True)
        thread.start()
        try:
            for _ in range(50):
                if "port" in holder:
                    break
                time.sleep(0.05)
            else:
                raise AssertionError("agent server did not bind")
            port = holder["port"]
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/agent", timeout=3) as resp:
                status = json.loads(resp.read().decode())
            assert status["provider"] == "grok"
            assert status["freebuffInstalled"] is True
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/session",
                data=json.dumps(
                    {"cwd": str(project), "argv": ["cmd"], "mode": "AGENT"}
                ).encode(),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": "Bearer tok",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=3) as resp:
                src = json.loads(resp.read().decode())
            switch = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/session/switch",
                data=json.dumps({"from": src["id"], "provider": "freebuff"}).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(switch, timeout=3) as resp:
                created = json.loads(resp.read().decode())
            assert created["ok"] is True, created
            assert created["mode"] == "FREEBUFF"
            sess = holder["server"].sessions[created["id"]]
            assert sess.cwd == str(project)
            assert sess.argv[0] == node
            assert sess.argv[1] == str(script)
            assert sess.mode == "FREEBUFF"
        finally:
            server = holder.get("server")
            if server is not None and getattr(server, "_server", None) is not None:

                async def stop() -> None:
                    server._server.close()
                    await server._server.wait_closed()

                fut = asyncio.run_coroutine_threadsafe(stop(), loop)
                try:
                    fut.result(timeout=5)
                except Exception:
                    pass
            loop.call_soon_threadsafe(loop.stop)
            thread.join(timeout=3)
            mod.reset_agent_cache()
            for key, value in old.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


if __name__ == "__main__":
    for fn in [
        test_ui_offers_both_agents,
        test_provider_defaults_to_grok,
        test_first_select_installs_freebuff_once,
        test_cmd_shim_uses_node_script,
        test_http_switch_keeps_cwd,
    ]:
        fn()
        print("ok", fn.__name__)
    print("all passed")
