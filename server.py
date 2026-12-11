#!/usr/bin/env python3
"""Adjutant command console (Windows): localhost web terminal around Grok Build."""
from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import mimetypes
import os
import secrets
import shutil
import signal
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime, timezone
from http import HTTPStatus
from pathlib import Path
from typing import Any

from conpty import ConPTY

BIND_DEFAULT = "127.0.0.1"
PORT_DEFAULT = 4747
UI_NAME = "adjutant-ui"
LLAMAFILE_DEFAULT = "http://127.0.0.1:8080"
LLAMAFILE_WAIT_DEFAULT = 90
PROVIDER_GROK = "grok"
PROVIDER_FREEBUFF = "freebuff"
PROVIDERS = (PROVIDER_GROK, PROVIDER_FREEBUFF)
_llamafile_start_lock = threading.Lock()
_agent_lock = threading.Lock()
_freebuff_cached: list[str] | None = None
_freebuff_cached_ok = False
_sudo_lock = threading.Lock()
_usage_lock = threading.Lock()
_usage_cache: dict[str, Any] = {"at": 0.0, "body": None}
USAGE_TTL_SEC = 15.0
USAGE_STALE_SEC = 120.0
BILLING_URL = "https://cli-chat-proxy.grok.com/v1/billing?format=credits"

HERE = Path(__file__).resolve().parent
WWW = HERE / "www"

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)


def _state_dir() -> Path:
    env = os.environ.get("ADJUTANT_STATE_DIR")
    if env:
        p = Path(env)
    else:
        local = os.environ.get("LOCALAPPDATA")
        p = Path(local) / UI_NAME if local else Path.home() / "AppData" / "Local" / UI_NAME
    p.mkdir(parents=True, exist_ok=True)
    return p


def state_path() -> Path:
    return _state_dir() / "server.json"


def log_path() -> Path:
    return _state_dir() / "server.log"


def bundled_clip() -> Path:
    return HERE / "www" / "sound" / "adjutant-online.wav"


def clip_path() -> Path:
    env = os.environ.get("ADJUTANT_ONLINE_CLIP")
    if env:
        return Path(env)
    local = os.environ.get("LOCALAPPDATA")
    base = Path(local) if local else Path.home() / "AppData" / "Local"
    return base / "adjutant" / "adjutant-online.wav"


def grok_home() -> Path:
    env = os.environ.get("GROK_HOME")
    return Path(env) if env else Path.home() / ".grok"


def _parse_dt(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def load_cli_auth(path: Path | None = None) -> dict[str, str] | None:
    """Session token for the CLI proxy. The key stays in this process."""
    auth_path = path or (grok_home() / "auth.json")
    try:
        store = json.loads(auth_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(store, dict):
        return None
    chosen: dict[str, Any] | None = None
    for name, entry in store.items():
        if not isinstance(entry, dict) or not entry.get("key") or not entry.get("user_id"):
            continue
        chosen = entry
        if "auth.x.ai" in str(name):
            break
    if chosen is None:
        return None
    return {"key": str(chosen["key"]), "user_id": str(chosen["user_id"])}


def grok_client_version(home: Path | None = None) -> str:
    path = (home or grok_home()) / "version.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return "0.0.0"
    version = payload.get("version") if isinstance(payload, dict) else None
    return str(version) if version else "0.0.0"


def interpret_credits(payload: Any) -> dict[str, Any]:
    """Weekly pool from GetGrokCreditsConfig. xAI reports a percent, not a token cap."""
    config = payload.get("config") if isinstance(payload, dict) else None
    if not isinstance(config, dict):
        return {"ok": False, "error": "billing response had no config"}
    used = config.get("creditUsagePercent")
    if isinstance(used, bool) or not isinstance(used, (int, float)):
        return {"ok": False, "error": "billing response had no usage percent"}
    used_f = float(used)
    period = config.get("currentPeriod")
    if not isinstance(period, dict):
        period = {}
    build_percent = None
    products = config.get("productUsage")
    if isinstance(products, list):
        for row in products:
            if not isinstance(row, dict) or row.get("product") != "GrokBuild":
                continue
            pct = row.get("usagePercent")
            if isinstance(pct, (int, float)) and not isinstance(pct, bool):
                build_percent = float(pct)
    prepaid = None
    balance = config.get("prepaidBalance")
    if isinstance(balance, dict):
        cents = balance.get("val")
        if isinstance(cents, (int, float)) and not isinstance(cents, bool):
            prepaid = int(cents)
    return {
        "ok": True,
        "usedPercent": used_f,
        "remainingPercent": max(0.0, 100.0 - used_f),
        "grokBuildPercent": build_percent,
        "periodStart": period.get("start") or config.get("billingPeriodStart"),
        "periodEnd": period.get("end") or config.get("billingPeriodEnd"),
        "periodType": period.get("type"),
        "prepaidCents": prepaid,
    }


def period_token_usage(sessions_root: Path, start: datetime, end: datetime) -> dict[str, int]:
    """Sum turn tokens whose end time falls in [start, end). Session totals are not added."""
    incoming = outgoing = total = sessions = 0
    if sessions_root.is_dir():
        for path in sessions_root.rglob("usage.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(data, dict):
                continue
            hit = False
            for turn in data.get("turns") or []:
                if not isinstance(turn, dict):
                    continue
                ended = _parse_dt(turn.get("endedAt"))
                if ended is None or ended < start or ended >= end:
                    continue
                hit = True
                inp = int(turn.get("inputTokens") or 0)
                out = int(turn.get("outputTokens") or 0)
                raw_total = turn.get("totalTokens")
                incoming += inp
                outgoing += out
                total += int(raw_total) if isinstance(raw_total, int) else inp + out
            if hit:
                sessions += 1
    return {
        "input": incoming,
        "output": outgoing,
        "total": total,
        "sessions": sessions,
    }


def fetch_credits(auth: dict[str, str], home: Path | None = None, timeout: float = 15.0) -> dict[str, Any]:
    request = urllib.request.Request(
        BILLING_URL,
        headers={
            "Authorization": f"Bearer {auth['key']}",
            "X-XAI-Token-Auth": "xai-grok-cli",
            "x-userid": auth["user_id"],
            "x-grok-client-version": grok_client_version(home),
            "Accept": "application/json",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
    except urllib.error.HTTPError as exc:
        return {"ok": False, "error": f"billing HTTP {exc.code}"}
    except (urllib.error.URLError, TimeoutError, OSError):
        return {"ok": False, "error": "billing request failed"}
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {"ok": False, "error": "billing response was not JSON"}
    return interpret_credits(payload)


def usage_snapshot(home: Path | None = None) -> dict[str, Any]:
    """Remaining weekly allowance plus tokens this PC recorded in that window."""
    now = time.monotonic()
    with _usage_lock:
        cached = _usage_cache.get("body")
        cached_at = float(_usage_cache.get("at") or 0.0)
        if isinstance(cached, dict) and cached.get("ok") and now - cached_at < USAGE_TTL_SEC:
            return cached

    root = home or grok_home()
    auth = load_cli_auth(root / "auth.json")
    if auth is None:
        body: dict[str, Any] = {"ok": False, "error": "Grok is not signed in"}
    else:
        body = fetch_credits(auth, root)
        if body.get("ok"):
            start = _parse_dt(body.get("periodStart"))
            end = _parse_dt(body.get("periodEnd"))
            if start is not None and end is not None:
                body["tokens"] = period_token_usage(root / "sessions", start, end)
            else:
                body["tokens"] = None
            body["note"] = "xAI reports this pool as a percent of the weekly allowance, not a token cap."

    with _usage_lock:
        if body.get("ok"):
            _usage_cache["at"] = time.monotonic()
            _usage_cache["body"] = body
            return body
        cached = _usage_cache.get("body")
        cached_at = float(_usage_cache.get("at") or 0.0)
        if isinstance(cached, dict) and cached.get("ok") and time.monotonic() - cached_at < USAGE_STALE_SEC:
            stale = dict(cached)
            stale["stale"] = True
            return stale
    return body


def agent_path() -> str | None:
    env = os.environ.get("ADJUTANT_AGENT")
    if env:
        return env
    grok_bin = Path.home() / ".grok" / "bin"
    for name in ("agent.exe", "agent", "grok.exe", "grok"):
        cand = grok_bin / name
        if cand.is_file():
            return str(cand)
    return shutil.which("agent") or shutil.which("grok")


def default_shell() -> list[str]:
    env_shell = os.environ.get("ADJUTANT_SHELL") or os.environ.get("SHELL")
    if env_shell:
        return [env_shell]
    pwsh = shutil.which("pwsh")
    if pwsh:
        return [pwsh, "-NoLogo"]
    powershell = shutil.which("powershell")
    if powershell:
        return [powershell, "-NoLogo"]
    return [os.environ.get("COMSPEC") or "cmd.exe"]


def pid_alive(pid: int) -> bool:
    import ctypes
    from ctypes import wintypes

    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    STILL_ACTIVE = 259
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.GetExitCodeProcess.restype = wintypes.BOOL
    k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return False
    code = wintypes.DWORD(0)
    ok = k32.GetExitCodeProcess(handle, ctypes.byref(code))
    k32.CloseHandle(handle)
    return bool(ok) and code.value == STILL_ACTIVE


def is_elevated() -> bool:
    import ctypes

    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except OSError:
        return False


def quote_win_arg(arg: str) -> str:
    if not arg or any(ch in arg for ch in ' \t"'):
        return '"' + arg.replace('"', '\\"') + '"'
    return arg


def relaunch_argv(cli_args: list[str]) -> list[str]:
    extra = list(cli_args)
    if "--elevated" not in extra:
        extra.insert(0, "--elevated")
    return extra


def should_relaunch_elevated(want_flag: bool, elevated: bool) -> bool:
    return bool(want_flag) and not bool(elevated)


def should_replace_server(require_elevated: bool, state_elevated: bool) -> bool:
    return bool(require_elevated) and not bool(state_elevated)


def relaunch_elevated(cli_args: list[str], *, show: bool = True) -> None:
    """UAC-relaunch this CLI so the daemon and Grok inherit an admin token."""
    import ctypes

    script = str(Path(__file__).resolve())
    params = " ".join(quote_win_arg(a) for a in [script, *relaunch_argv(cli_args)])
    rc = int(
        ctypes.windll.shell32.ShellExecuteW(
            None,
            "runas",
            sys.executable,
            params,
            os.getcwd(),
            1 if show else 0,
        )
    )
    if rc <= 32:
        raise SystemExit(f"adjutant: elevation declined or failed (ShellExecute {rc})")


def load_state() -> dict[str, Any] | None:
    p = state_path()
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    pid = data.get("pid")
    if not isinstance(pid, int):
        return None
    if not pid_alive(pid):
        return None
    return data


def save_state(data: dict[str, Any]) -> None:
    p = state_path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(p)


def clear_state() -> None:
    try:
        state_path().unlink()
    except FileNotFoundError:
        pass


def ensure_default_clip() -> Path:
    """Return the boot clip if the user has supplied one. Do not synthesize."""
    wav = clip_path()
    bundled = bundled_clip()
    if wav.is_file():
        return wav
    if bundled.is_file():
        return bundled
    raise FileNotFoundError("adjutant-online.wav is missing")


def run_tui(argv: list[str]) -> None:
    agent = agent_path()
    if not agent:
        raise SystemExit("adjutant: grok build is not installed (agent/grok not found)")
    os.execv(agent, [agent, *argv])


def open_browser(url: str) -> None:
    candidates = [
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
        / "Google"
        / "Chrome"
        / "Application"
        / "chrome.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
        / "Google"
        / "Chrome"
        / "Application"
        / "chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
        / "Microsoft"
        / "Edge"
        / "Application"
        / "msedge.exe",
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
        / "Microsoft"
        / "Edge"
        / "Application"
        / "msedge.exe",
    ]
    chrome = next((str(p) for p in candidates if p and p.is_file()), None)
    chrome = chrome or shutil.which("chrome") or shutil.which("msedge")
    if chrome:
        subprocess_detach(
            [
                chrome,
                f"--app={url}",
                "--new-window",
                "--autoplay-policy=no-user-gesture-required",
                "--window-size=1440,900",
            ]
        )
        return
    try:
        webbrowser.open(url, new=1)
        return
    except Exception:
        pass
    print("adjutant: open this URL in a browser:", url)


def subprocess_detach(cmd: list[str], cwd: str | None = None, env: dict[str, str] | None = None) -> subprocess.Popen:
    return subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        cwd=cwd,
        env=env,
        creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
        close_fds=False,
    )


# --- WebSocket -------------------------------------------------------------

WS_MAGIC = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
OP_CONT, OP_TEXT, OP_BIN, OP_CLOSE, OP_PING, OP_PONG = 0, 1, 2, 8, 9, 10


def ws_accept_key(key: str) -> str:
    digest = hashlib.sha1(key.encode("ascii") + WS_MAGIC).digest()
    return base64.b64encode(digest).decode("ascii")


def ws_pack(payload: bytes, opcode: int = OP_BIN) -> bytes:
    n = len(payload)
    header = bytearray()
    header.append(0x80 | opcode)
    if n < 126:
        header.append(n)
    elif n < 65536:
        header.append(126)
        header.extend(struct.pack("!H", n))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", n))
    return bytes(header) + payload


async def ws_read_frame(reader: asyncio.StreamReader) -> tuple[int, bytes]:
    hdr = await reader.readexactly(2)
    opcode = hdr[0] & 0x0F
    masked = bool(hdr[1] & 0x80)
    length = hdr[1] & 0x7F
    if length == 126:
        length = struct.unpack("!H", await reader.readexactly(2))[0]
    elif length == 127:
        length = struct.unpack("!Q", await reader.readexactly(8))[0]
    mask = await reader.readexactly(4) if masked else b""
    payload = await reader.readexactly(length) if length else b""
    if masked:
        payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    return opcode, payload


# --- PTY -------------------------------------------------------------------

def pty_env(cols: int, rows: int, grok_palette: bool = False) -> dict[str, str]:
    """Environment for ConPTY children.

    Agent sessions advertise truecolor so Oscura Midnight can render as designed.
    Override the theme with ADJUTANT_GROK_THEME if needed.
    """
    env = os.environ.copy()
    env["COLUMNS"] = str(cols)
    env["LINES"] = str(rows)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["ADJUTANT_ELEVATED"] = "1" if is_elevated() else "0"
    env["TERM"] = "xterm-256color"
    env["COLORTERM"] = "truecolor"
    if grok_palette:
        theme = os.environ.get("ADJUTANT_GROK_THEME") or "oscura-midnight"
        env["GROK_THEME"] = theme
        env["LC_GROK_THEME"] = theme
        env["GROK_APPEARANCE"] = "dark"
        env["LC_GROK_APPEARANCE"] = "dark"
    return env


# --- HTTP / server ---------------------------------------------------------

class Session:
    def __init__(self, sid: str, cwd: str, argv: list[str], mode: str) -> None:
        self.id = sid
        self.cwd = cwd
        self.argv = argv
        self.mode = mode
        self.created = time.time()
        self.pty: ConPTY | None = None
        self.pid: int | None = None
        self.started = False
        self.ready = asyncio.Event()
        self.out_q: asyncio.Queue[bytes | None] | None = None


class ConsoleServer:
    def __init__(self, bind: str, port: int, token: str) -> None:
        self.bind = bind
        self.port = port
        self.token = token
        self.sessions: dict[str, Session] = {}
        self._server: asyncio.base_events.Server | None = None

    def create_session(self, cwd: str, argv: list[str], mode: str) -> Session:
        sid = secrets.token_urlsafe(12)
        sess = Session(sid, cwd, argv, mode)
        self.sessions[sid] = sess
        return sess

    def _session_cwd(self, from_id: str) -> str:
        src = self.sessions.get(from_id)
        if src and src.cwd and os.path.isdir(src.cwd):
            return src.cwd
        for sess in self.sessions.values():
            if sess.cwd and os.path.isdir(sess.cwd):
                return sess.cwd
        return os.getcwd()

    async def start(self) -> None:
        self._server = await asyncio.start_server(
            self._handle, host=self.bind, port=self.port
        )
        sockets = self._server.sockets or []
        if sockets:
            self.port = sockets[0].getsockname()[1]
        save_state(
            {
                "pid": os.getpid(),
                "port": self.port,
                "bind": self.bind,
                "token": self.token,
                "elevated": is_elevated(),
            }
        )

    async def serve_forever(self) -> None:
        assert self._server is not None
        async with self._server:
            await self._server.serve_forever()

    async def _handle(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            line = await asyncio.wait_for(reader.readline(), timeout=15)
            if not line:
                writer.close()
                return
            parts = line.decode("iso-8859-1").strip().split()
            if len(parts) < 2:
                await self._send_status(writer, HTTPStatus.BAD_REQUEST)
                return
            method, raw_path = parts[0], parts[1]
            headers: dict[str, str] = {}
            while True:
                raw = await reader.readline()
                if raw in (b"\r\n", b"\n", b""):
                    break
                if b":" not in raw:
                    continue
                k, v = raw.decode("iso-8859-1").split(":", 1)
                headers[k.strip().lower()] = v.strip()
            parsed = urllib.parse.urlparse(raw_path)
            path = urllib.parse.unquote(parsed.path)
            query = urllib.parse.parse_qs(parsed.query)
            if (
                headers.get("upgrade", "").lower() == "websocket"
                and path.startswith("/ws/")
            ):
                await self._websocket(reader, writer, headers, path)
                return
            body = b""
            n = int(headers.get("content-length") or 0)
            if n:
                body = await reader.readexactly(n)
            await self._http(writer, method, path, query, headers, body)
        except (asyncio.IncompleteReadError, ConnectionError, TimeoutError):
            pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    async def _http(
        self,
        writer: asyncio.StreamWriter,
        method: str,
        path: str,
        query: dict[str, list[str]],
        headers: dict[str, str],
        body: bytes,
    ) -> None:
        if method == "GET" and path == "/health":
            await self._send_json(
                writer,
                {"ok": True, "pid": os.getpid(), "elevated": is_elevated()},
            )
            return
        if method == "GET" and path == "/api/usage":
            await self._send_json(writer, await asyncio.to_thread(usage_snapshot))
            return
        if method == "GET" and path == "/api/meta":
            await self._send_json(
                writer,
                {
                    "ok": True,
                    "cwd": os.getcwd(),
                    "has_sound": clip_path().is_file(),
                    "platform": "windows",
                    "elevated": is_elevated(),
                },
            )
            return
        if method == "GET" and path == "/api/agent":
            await self._send_json(writer, await asyncio.to_thread(agent_status))
            return
        if method == "POST" and path == "/api/agent":
            try:
                payload = json.loads(body.decode() or "{}")
            except json.JSONDecodeError:
                await self._send_status(writer, HTTPStatus.BAD_REQUEST)
                return
            provider = str(payload.get("provider") or "")
            persist = bool(payload.get("persist", True))
            await self._send_json(
                writer, await asyncio.to_thread(select_provider, provider, persist)
            )
            return
        if method == "POST" and path == "/api/session/switch":
            try:
                payload = json.loads(body.decode() or "{}")
            except json.JSONDecodeError:
                await self._send_status(writer, HTTPStatus.BAD_REQUEST)
                return
            provider = str(payload.get("provider") or "")
            from_id = str(payload.get("from") or "")
            prepared = await asyncio.to_thread(prepare_switched_session, provider)
            if not prepared.get("ok"):
                await self._send_json(writer, prepared)
                return
            cwd = self._session_cwd(from_id)
            sess = self.create_session(cwd, prepared["argv"], prepared["mode"])
            await self._send_json(
                writer,
                {
                    "ok": True,
                    "id": sess.id,
                    "provider": prepared["provider"],
                    "mode": prepared["mode"],
                },
            )
            return
        if method == "GET" and path == "/api/llamafile":
            await self._send_json(writer, await asyncio.to_thread(probe_llamafile))
            return
        if method == "POST" and path == "/api/llamafile":
            await self._send_json(writer, await asyncio.to_thread(start_llamafile))
            return
        if method == "GET" and path == "/api/sudo":
            await self._send_json(writer, await asyncio.to_thread(probe_sudo))
            return
        if method == "POST" and path == "/api/sudo":
            try:
                payload = json.loads(body.decode() or "{}")
            except json.JSONDecodeError:
                await self._send_status(writer, HTTPStatus.BAD_REQUEST)
                return
            await self._send_json(
                writer, await asyncio.to_thread(set_sudo, bool(payload.get("enabled")))
            )
            return
        if method == "GET" and path == "/api/sudo-app":
            await self._send_json(writer, await asyncio.to_thread(sudo_app_status))
            return
        if method == "POST" and path == "/api/sudo-app":
            await self._send_json(
                writer,
                {
                    "ok": True,
                    "installed": False,
                    "declined": True,
                    "note": "Windows uses the SUDO switch directly (no helper app).",
                },
            )
            return
        if method == "POST" and path == "/api/session":
            if not self._authorized(headers, query):
                await self._send_status(writer, HTTPStatus.UNAUTHORIZED)
                return
            try:
                payload = json.loads(body.decode() or "{}")
            except json.JSONDecodeError:
                await self._send_status(writer, HTTPStatus.BAD_REQUEST)
                return
            cwd = payload.get("cwd") or os.getcwd()
            argv = payload.get("argv")
            mode = payload.get("mode") or "AGENT"
            if not isinstance(argv, list) or not argv:
                await self._send_status(writer, HTTPStatus.BAD_REQUEST)
                return
            argv = [str(x) for x in argv]
            sess = self.create_session(str(cwd), argv, str(mode))
            url = f"http://{self.bind}:{self.port}/?s={sess.id}"
            await self._send_json(writer, {"id": sess.id, "url": url})
            return
        if method == "POST" and path == "/api/session/clone":
            try:
                payload = json.loads(body.decode() or "{}")
            except json.JSONDecodeError:
                await self._send_status(writer, HTTPStatus.BAD_REQUEST)
                return
            src = self.sessions.get(str(payload.get("from") or ""))
            if src is None:
                await self._send_status(writer, HTTPStatus.NOT_FOUND)
                return
            sess = self.create_session(src.cwd, list(src.argv), src.mode)
            url = f"http://{self.bind}:{self.port}/?s={sess.id}"
            await self._send_json(writer, {"ok": True, "id": sess.id, "url": url})
            return
        if method == "GET" and path == "/sound/online.wav":
            wav = clip_path()
            if not wav.is_file():
                try:
                    wav = ensure_default_clip()
                except OSError:
                    wav = clip_path()
            if wav.is_file():
                await self._send_file(writer, wav)
            else:
                await self._send_status(writer, HTTPStatus.NOT_FOUND)
            return
        if method != "GET":
            await self._send_status(writer, HTTPStatus.METHOD_NOT_ALLOWED)
            return
        await self._static(writer, path)

    def _authorized(self, headers: dict[str, str], query: dict[str, list[str]]) -> bool:
        auth = headers.get("authorization", "")
        if auth.lower().startswith("bearer ") and auth.split(" ", 1)[1] == self.token:
            return True
        got = (query.get("k") or [None])[0]
        return got == self.token

    async def _static(self, writer: asyncio.StreamWriter, path: str) -> None:
        rel = path.lstrip("/") or "index.html"
        if rel.endswith("/"):
            rel += "index.html"
        target = (WWW / rel).resolve()
        try:
            target.relative_to(WWW.resolve())
        except ValueError:
            await self._send_status(writer, HTTPStatus.FORBIDDEN)
            return
        if not target.is_file():
            await self._send_status(writer, HTTPStatus.NOT_FOUND)
            return
        await self._send_file(writer, target)

    async def _send_file(self, writer: asyncio.StreamWriter, path: Path) -> None:
        data = path.read_bytes()
        mime, _ = mimetypes.guess_type(str(path))
        extra = {
            ".js": "application/javascript",
            ".mjs": "application/javascript",
            ".css": "text/css",
            ".html": "text/html; charset=utf-8",
            ".svg": "image/svg+xml",
            ".wav": "audio/wav",
            ".ttf": "font/ttf",
            ".woff2": "font/woff2",
        }
        content_type = extra.get(path.suffix, mime or "application/octet-stream")
        await self._send(
            writer, HTTPStatus.OK, data, {"Content-Type": content_type}
        )

    async def _send_json(self, writer: asyncio.StreamWriter, obj: Any, status: HTTPStatus = HTTPStatus.OK) -> None:
        data = json.dumps(obj).encode()
        await self._send(
            writer,
            status,
            data,
            {"Content-Type": "application/json"},
        )

    async def _send_status(self, writer: asyncio.StreamWriter, status: HTTPStatus) -> None:
        body = f"{status.value} {status.phrase}\n".encode()
        await self._send(writer, status, body, {"Content-Type": "text/plain"})

    async def _send(
        self,
        writer: asyncio.StreamWriter,
        status: HTTPStatus,
        body: bytes,
        headers: dict[str, str],
    ) -> None:
        out = [
            f"HTTP/1.1 {status.value} {status.phrase}",
            f"Content-Length: {len(body)}",
            "Connection: close",
        ]
        for k, v in headers.items():
            out.append(f"{k}: {v}")
        writer.write(("\r\n".join(out) + "\r\n\r\n").encode("ascii") + body)
        await writer.drain()

    async def _websocket(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        headers: dict[str, str],
        path: str,
    ) -> None:
        sid = path.rsplit("/", 1)[-1]
        sess = self.sessions.get(sid)
        key = headers.get("sec-websocket-key")
        if not sess or not key:
            await self._send_status(writer, HTTPStatus.NOT_FOUND)
            return
        accept = ws_accept_key(key)
        writer.write(
            (
                "HTTP/1.1 101 Switching Protocols\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept}\r\n"
                "\r\n"
            ).encode("ascii")
        )
        await writer.drain()

        write_lock = asyncio.Lock()

        async def send(payload: bytes, opcode: int = OP_BIN) -> None:
            async with write_lock:
                try:
                    writer.write(ws_pack(payload, opcode))
                    await writer.drain()
                except (ConnectionError, RuntimeError):
                    pass

        cols, rows = 120, 36

        async def pump_pty() -> None:
            assert sess.out_q is not None
            while True:
                chunk = await sess.out_q.get()
                if chunk is None:
                    break
                await send(chunk, OP_BIN)

        async def pump_ws() -> None:
            nonlocal cols, rows
            while True:
                opcode, payload = await ws_read_frame(reader)
                if opcode in (OP_CLOSE,):
                    await send(b"", OP_CLOSE)
                    break
                if opcode == OP_PING:
                    await send(payload, OP_PONG)
                    continue
                if opcode == OP_PONG:
                    continue
                if opcode in (OP_TEXT, OP_BIN) and payload.startswith(b"{") and sess.pty is not None:
                    try:
                        msg = json.loads(payload.decode())
                    except (json.JSONDecodeError, UnicodeDecodeError):
                        msg = None
                    if isinstance(msg, dict) and msg.get("type") == "resize":
                        cols = int(msg.get("cols") or cols)
                        rows = int(msg.get("rows") or rows)
                        try:
                            sess.pty.resize(rows, cols)
                        except OSError:
                            pass
                        continue
                if not sess.started:
                    if opcode in (OP_TEXT, OP_BIN) and payload.startswith(b"{"):
                        try:
                            msg = json.loads(payload.decode())
                        except (json.JSONDecodeError, UnicodeDecodeError):
                            msg = None
                        if isinstance(msg, dict) and msg.get("type") == "resize":
                            cols = int(msg.get("cols") or cols)
                            rows = int(msg.get("rows") or rows)
                            self._spawn(sess, cols, rows)
                            await send(
                                json.dumps(
                                    {
                                        "type": "meta",
                                        "cwd": sess.cwd,
                                        "mode": sess.mode,
                                    }
                                ).encode(),
                                OP_TEXT,
                            )
                            continue
                    self._spawn(sess, cols, rows)
                if sess.pty is not None and payload:
                    try:
                        sess.pty.write(payload)
                    except OSError:
                        break

        tasks = [
            asyncio.create_task(pump_ws()),
            asyncio.create_task(self._pty_after_start(sess, pump_pty)),
        ]
        try:
            done, pending = await asyncio.wait(
                tasks, return_when=asyncio.FIRST_COMPLETED
            )
            for task in pending:
                task.cancel()
            for task in pending:
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass
            for task in done:
                if task.cancelled():
                    continue
                try:
                    exc = task.exception()
                except (asyncio.CancelledError, Exception):
                    exc = None
                if exc and not isinstance(
                    exc, (asyncio.IncompleteReadError, ConnectionError)
                ):
                    pass
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            try:
                await send(
                    json.dumps({"type": "exit", "code": self._wait_code(sess)}).encode(),
                    OP_TEXT,
                )
            except Exception:
                pass
            self._reap(sess)

    async def _pty_after_start(self, sess: Session, pump_pty) -> None:
        try:
            await asyncio.wait_for(sess.ready.wait(), timeout=30)
        except asyncio.TimeoutError:
            return
        await pump_pty()

    def _spawn(self, sess: Session, cols: int, rows: int) -> None:
        if sess.started:
            return
        loop = asyncio.get_running_loop()
        q: asyncio.Queue[bytes | None] = asyncio.Queue()
        sess.out_q = q
        pty = ConPTY()
        env = pty_env(cols, rows, grok_palette=sess.mode == "AGENT")
        if sess.mode == "FREEBUFF":
            env["FORCE_COLOR"] = "1"
        cwd = sess.cwd if sess.cwd and os.path.isdir(sess.cwd) else os.getcwd()
        pty.spawn(sess.argv, cwd, cols, rows, env=env)

        def on_data(chunk: bytes | None) -> None:
            loop.call_soon_threadsafe(q.put_nowait, chunk)

        pty.start_reader(on_data)
        sess.pty = pty
        sess.pid = pty.pid
        sess.started = True
        sess.ready.set()

    def _wait_code(self, sess: Session) -> int | None:
        if sess.pty is None:
            return None
        return sess.pty.poll_exit()

    def _reap(self, sess: Session) -> None:
        if sess.pty is not None:
            try:
                sess.pty.close()
            except OSError:
                pass
            sess.pty = None
        sess.pid = None
        self.sessions.pop(sess.id, None)


def reset_agent_cache() -> None:
    global _freebuff_cached, _freebuff_cached_ok
    _freebuff_cached = None
    _freebuff_cached_ok = False


def agent_pref_path() -> Path:
    return _state_dir() / "agent.json"


def load_agent_provider() -> str:
    try:
        data = json.loads(agent_pref_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return PROVIDER_GROK
    name = data.get("provider") if isinstance(data, dict) else None
    if name in PROVIDERS:
        return str(name)
    return PROVIDER_GROK


def save_agent_provider(name: str) -> None:
    if name not in PROVIDERS:
        return
    path = agent_pref_path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"provider": name}, indent=2) + "\n", encoding="utf-8")
    if os.name != "nt":
        tmp.chmod(0o600)
    tmp.replace(path)


def _node_exe() -> str | None:
    return shutil.which("node") or shutil.which("node.exe")


def _npm_exe() -> str | None:
    return shutil.which("npm") or shutil.which("npm.cmd")


def _argv_for_path(path: Path) -> list[str] | None:
    if not path.is_file():
        return None
    suffix = path.suffix.lower()
    if suffix in {".js", ".mjs", ".cjs"}:
        node = _node_exe()
        if not node:
            return None
        return [node, str(path)]
    if os.name == "nt" and suffix in {".cmd", ".bat"}:
        return [os.environ.get("COMSPEC") or "cmd.exe", "/d", "/c", str(path)]
    return [str(path)]


def _package_bin_script(pkg_dir: Path) -> Path | None:
    meta_path = pkg_dir / "package.json"
    if not meta_path.is_file():
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    bin_field = meta.get("bin") if isinstance(meta, dict) else None
    rel: str | None = None
    if isinstance(bin_field, str):
        rel = bin_field
    elif isinstance(bin_field, dict):
        chosen = bin_field.get("freebuff")
        if isinstance(chosen, str):
            rel = chosen
        else:
            for value in bin_field.values():
                if isinstance(value, str):
                    rel = value
                    break
    if not rel:
        return None
    script = (pkg_dir / rel).resolve()
    return script if script.is_file() else None


def _launch_from_bin_dir(bin_dir: Path) -> list[str] | None:
    node = _node_exe()
    packages = [
        bin_dir / "node_modules" / "freebuff",
        bin_dir.parent / "lib" / "node_modules" / "freebuff",
        bin_dir.parent / "node_modules" / "freebuff",
    ]
    for pkg in packages:
        script = _package_bin_script(pkg)
        if script and node:
            return [node, str(script)]
    for name in ("freebuff", "freebuff.exe", "freebuff.cmd", "freebuff.bat"):
        argv = _argv_for_path(bin_dir / name)
        if argv:
            return argv
    return None


def _npm_cmd(args: list[str], timeout: float) -> Any:
    import subprocess

    npm = _npm_exe()
    if not npm:
        raise OSError("npm not found")
    if os.name == "nt":
        return subprocess.run(
            subprocess.list2cmdline([npm, *args]),
            capture_output=True,
            text=True,
            timeout=timeout,
            shell=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    return subprocess.run(
        [npm, *args],
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def _npm_global_bin() -> Path | None:
    import subprocess

    if not _npm_exe():
        return None
    try:
        proc = _npm_cmd(["prefix", "-g"], 30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
    if proc.returncode != 0 or not lines:
        return None
    root = Path(lines[-1])
    if not root.is_dir():
        return None
    if os.name == "nt":
        return root
    bin_dir = root / "bin"
    return bin_dir if bin_dir.is_dir() else root


def _resolve_freebuff() -> list[str] | None:
    override = os.environ.get("ADJUTANT_FREEBUFF")
    if override:
        return _argv_for_path(Path(override))
    found = shutil.which("freebuff")
    if found:
        path = Path(found)
        if os.name == "nt" and path.suffix.lower() in {".cmd", ".bat"}:
            launched = _launch_from_bin_dir(path.parent)
            if launched:
                return launched
        argv = _argv_for_path(path)
        if argv:
            return argv
    bin_dir = _npm_global_bin()
    if bin_dir is None:
        return None
    return _launch_from_bin_dir(bin_dir)


def freebuff_argv() -> list[str] | None:
    global _freebuff_cached, _freebuff_cached_ok
    if _freebuff_cached_ok:
        return list(_freebuff_cached) if _freebuff_cached else None
    argv = _resolve_freebuff()
    _freebuff_cached = argv
    _freebuff_cached_ok = True
    return list(argv) if argv else None


def _proc_tail(proc: Any) -> str:
    text = f"{getattr(proc, 'stderr', '') or ''}\n{getattr(proc, 'stdout', '') or ''}"
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return lines[-1][:300] if lines else ""


def install_freebuff() -> dict[str, Any]:
    """Install the freebuff CLI the first time Adjutant FB is selected.

    The original A.UI install does not add this agent. Later selections reuse
    the binary already on disk.
    """
    import subprocess

    if freebuff_argv():
        return {"ok": True, "installed": True, "already": True}
    if not _npm_exe():
        return {
            "ok": False,
            "installed": False,
            "already": False,
            "error": "Node.js npm is required to install freebuff",
        }
    print("adjutant: installing freebuff (npm install -g freebuff)", flush=True)
    try:
        proc = _npm_cmd(["install", "-g", "--no-fund", "--no-audit", "freebuff"], 600)
    except subprocess.TimeoutExpired:
        return {
            "ok": False,
            "installed": False,
            "already": False,
            "error": "npm install -g freebuff timed out",
        }
    except OSError as exc:
        return {"ok": False, "installed": False, "already": False, "error": str(exc)}
    reset_agent_cache()
    if proc.returncode != 0 or not freebuff_argv():
        detail = _proc_tail(proc) or f"npm exited {proc.returncode}"
        return {"ok": False, "installed": False, "already": False, "error": detail}
    return {"ok": True, "installed": True, "already": False}


def provider_command(provider: str) -> tuple[list[str], str] | None:
    if provider == PROVIDER_FREEBUFF:
        argv = freebuff_argv()
        if not argv:
            return None
        return list(argv), "FREEBUFF"
    if provider != PROVIDER_GROK:
        return None
    agent = agent_path()
    if not agent:
        return None
    return [agent], "AGENT"


def select_provider(provider: str, persist: bool = True) -> dict[str, Any]:
    if provider not in PROVIDERS:
        return {
            "ok": False,
            "provider": load_agent_provider(),
            "error": "unknown coding agent",
        }
    with _agent_lock:
        if provider == PROVIDER_FREEBUFF:
            installed = install_freebuff()
            if not installed.get("ok"):
                installed["provider"] = load_agent_provider()
                return installed
            if persist:
                save_agent_provider(PROVIDER_FREEBUFF)
            return {
                "ok": True,
                "provider": PROVIDER_FREEBUFF,
                "installed": True,
                "already": bool(installed.get("already")),
                "mode": "FREEBUFF",
            }
        if not agent_path():
            return {
                "ok": False,
                "provider": load_agent_provider(),
                "installed": False,
                "error": "Grok Build is not installed",
            }
        if persist:
            save_agent_provider(PROVIDER_GROK)
        return {
            "ok": True,
            "provider": PROVIDER_GROK,
            "installed": True,
            "already": True,
            "mode": "AGENT",
        }


def agent_status() -> dict[str, Any]:
    provider = load_agent_provider()
    freebuff_ready = freebuff_argv() is not None
    if provider == PROVIDER_FREEBUFF and not freebuff_ready:
        provider = PROVIDER_GROK
    return {
        "ok": True,
        "provider": provider,
        "freebuffInstalled": freebuff_ready,
        "grokInstalled": agent_path() is not None,
        "choices": [
            {"id": PROVIDER_GROK, "label": "Grok (adjutant)"},
            {"id": PROVIDER_FREEBUFF, "label": "Adjutant FB"},
        ],
    }


def prepare_switched_session(provider: str) -> dict[str, Any]:
    if provider not in PROVIDERS:
        return {
            "ok": False,
            "error": "unknown coding agent",
            "provider": load_agent_provider(),
        }
    cmd = provider_command(provider)
    if cmd is None:
        error = (
            "freebuff is not installed"
            if provider == PROVIDER_FREEBUFF
            else "Grok Build is not installed"
        )
        return {"ok": False, "error": error, "provider": load_agent_provider()}
    argv, mode = cmd
    return {"ok": True, "provider": provider, "argv": list(argv), "mode": mode}


def llamafile_base() -> str:
    return (os.environ.get("ADJUTANT_LLAMAFILE") or LLAMAFILE_DEFAULT).rstrip("/")


def llamafile_root() -> Path:
    env = os.environ.get("ADJUTANT_LLAMAFILE_ROOT")
    if env:
        return Path(env)
    return Path.home() / "llamafile-pentest"


def llamafile_wait_secs() -> float:
    raw = os.environ.get("ADJUTANT_LLAMAFILE_WAIT")
    if not raw:
        return float(LLAMAFILE_WAIT_DEFAULT)
    try:
        return max(3.0, float(raw))
    except ValueError:
        return float(LLAMAFILE_WAIT_DEFAULT)


def probe_llamafile() -> dict[str, Any]:
    import urllib.request

    base = llamafile_base()
    url = base + "/health"
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            raw = resp.read().decode("utf-8", "replace")
            status = resp.status
        ok = status == 200
        try:
            payload = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            payload = {}
        if isinstance(payload, dict) and payload.get("status") and payload["status"] != "ok":
            ok = False
        return {"ok": ok, "url": base + "/", "status": payload.get("status") if isinstance(payload, dict) else None}
    except Exception:
        return {"ok": False, "url": base + "/", "status": "offline"}


def _llamafile_launcher(root: Path) -> list[str] | None:
    for name in ("run.bat", "run.cmd", "run.ps1", "run.sh"):
        script = root / name
        if script.is_file():
            if name.endswith(".ps1"):
                ps = shutil.which("pwsh") or shutil.which("powershell") or "powershell"
                return [ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)]
            return [str(script)]
    exes = sorted(root.glob("*.llamafile.exe")) + sorted(root.glob("llamafile*.exe"))
    if exes:
        parsed = urllib.parse.urlparse(llamafile_base())
        host = parsed.hostname or "127.0.0.1"
        port = str(parsed.port or 8080)
        return [str(exes[0]), "--host", host, "--port", port]
    return None


def start_llamafile() -> dict[str, Any]:
    probe = probe_llamafile()
    if probe.get("ok"):
        probe["started"] = False
        return probe

    with _llamafile_start_lock:
        probe = probe_llamafile()
        if probe.get("ok"):
            probe["started"] = False
            return probe

        root = llamafile_root()
        cmd = _llamafile_launcher(root)
        if cmd is None:
            return {
                "ok": False,
                "url": llamafile_base() + "/",
                "status": "missing",
                "error": f"llamafile launcher not found under {root} (run.bat / run.ps1 / *.llamafile.exe)",
                "started": False,
            }

        parsed = urllib.parse.urlparse(llamafile_base())
        env = os.environ.copy()
        env["HOST"] = parsed.hostname or "127.0.0.1"
        env["PORT"] = str(parsed.port or 8080)

        log_path_lf = root / "logs" / "llamafile.log"
        log_path_lf.parent.mkdir(parents=True, exist_ok=True)
        log_f = log_path_lf.open("a", encoding="utf-8")
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(root),
                env=env,
                stdout=log_f,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                creationflags=CREATE_NEW_PROCESS_GROUP,
                close_fds=False,
            )
        except OSError as exc:
            log_f.close()
            return {
                "ok": False,
                "url": llamafile_base() + "/",
                "status": "error",
                "error": str(exc),
                "started": False,
            }
        finally:
            try:
                log_f.close()
            except OSError:
                pass

        deadline = time.time() + llamafile_wait_secs()
        while time.time() < deadline:
            if proc.poll() is not None:
                tail = ""
                try:
                    tail = log_path_lf.read_text(encoding="utf-8", errors="replace")[-400:]
                except OSError:
                    pass
                return {
                    "ok": False,
                    "url": llamafile_base() + "/",
                    "status": "exited",
                    "error": (tail.strip() or f"llamafile exited {proc.returncode}"),
                    "started": False,
                    "pid": proc.pid,
                }
            probe = probe_llamafile()
            if probe.get("ok"):
                probe["started"] = True
                probe["pid"] = proc.pid
                return probe
            time.sleep(0.4)

        return {
            "ok": False,
            "url": llamafile_base() + "/",
            "status": "timeout",
            "error": "llamafile did not become ready in time",
            "started": False,
            "pid": proc.pid,
        }


def _sudo_exe() -> str | None:
    return shutil.which("sudo")


def _sudo_reg_enabled() -> int | None:
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Sudo",
        ) as key:
            val, _ = winreg.QueryValueEx(key, "Enabled")
            return int(val)
    except OSError:
        return None


def sudo_passwordless() -> bool:
    """Windows analogue: sudo.exe is enabled (any non-zero mode)."""
    val = _sudo_reg_enabled()
    if val is not None:
        return val != 0
    exe = _sudo_exe()
    if not exe:
        return False
    try:
        proc = subprocess.run(
            [exe],
            capture_output=True,
            text=True,
            timeout=4,
            creationflags=CREATE_NO_WINDOW,
        )
        blob = (proc.stdout or "") + (proc.stderr or "")
        return "disabled" not in blob.lower()
    except (OSError, subprocess.TimeoutExpired):
        return False


def probe_sudo() -> dict[str, Any]:
    exe = _sudo_exe()
    enabled = sudo_passwordless()
    mode = _sudo_reg_enabled()
    return {
        "ok": True,
        "enabled": enabled,
        "helper": exe,
        "elevated": is_elevated(),
        "mode": mode,
        "platform": "windows",
        "managed": exe is not None,
        "user": os.environ.get("USERNAME") or os.environ.get("USER") or "",
    }


def _run_sudo_config(enable: bool) -> dict[str, Any]:
    exe = _sudo_exe()
    if exe is None:
        return {
            "ok": False,
            "enabled": False,
            "error": "Windows sudo.exe not found (needs Windows 11 24H2+)",
            "needs_password": False,
        }
    args = [exe, "config", "--enable", "normal" if enable else "disable"]
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=20,
            creationflags=CREATE_NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        return {
            "ok": False,
            "enabled": sudo_passwordless(),
            "error": "sudo config timed out",
            "needs_password": True,
        }
    except OSError as exc:
        return {
            "ok": False,
            "enabled": sudo_passwordless(),
            "error": str(exc),
            "needs_password": True,
        }
    err = (proc.stderr or proc.stdout or "").strip()
    ok = proc.returncode == 0
    if not ok and not is_elevated():
        return {
            "ok": False,
            "enabled": sudo_passwordless(),
            "error": err or "enable Windows sudo from an elevated Adjutant (Run as administrator)",
            "needs_password": True,
        }
    return {
        "ok": ok,
        "enabled": sudo_passwordless(),
        "error": "" if ok else (err or f"sudo config exited {proc.returncode}"),
        "needs_password": (not ok) and (not is_elevated()),
    }


def set_sudo(enabled: bool) -> dict[str, Any]:
    with _sudo_lock:
        return _run_sudo_config(enabled)


def sudo_app_status() -> dict[str, Any]:
    # No separate NOPASSWD helper on Windows — the footer switch is enough.
    return {
        "ok": True,
        "installed": False,
        "declined": True,
        "launcher": None,
        "platform": "windows",
    }


def post_session(state: dict[str, Any], cwd: str, argv: list[str], mode: str) -> dict[str, Any]:
    import urllib.request

    url = f"http://{state['bind']}:{state['port']}/api/session"
    req = urllib.request.Request(
        url,
        data=json.dumps({"cwd": cwd, "argv": argv, "mode": mode}).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {state['token']}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=3) as resp:
        return json.loads(resp.read().decode())


def health_ok(state: dict[str, Any]) -> bool:
    import urllib.request

    url = f"http://{state['bind']}:{state['port']}/health"
    try:
        with urllib.request.urlopen(url, timeout=1) as resp:
            return resp.status == 200
    except Exception:
        return False


def stop_server(*, quiet: bool = False) -> None:
    state = load_state()
    if not state:
        if not quiet:
            print("adjutant: console is not running")
        return
    pid = state["pid"]
    if not pid_alive(pid):
        clear_state()
        if not quiet:
            print("adjutant: stale process cleared")
        return
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        try:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True,
                creationflags=CREATE_NO_WINDOW,
            )
        except OSError:
            pass
    for _ in range(40):
        if not pid_alive(pid):
            break
        time.sleep(0.05)
    else:
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            creationflags=CREATE_NO_WINDOW,
        )
    clear_state()
    if not quiet:
        print("adjutant: console stopped")


def sys_executable() -> str:
    return sys.executable


def start_daemon(bind: str, port: int) -> dict[str, Any]:
    log = log_path().open("a", encoding="utf-8")
    proc = subprocess.Popen(
        [sys_executable(), str(Path(__file__).resolve()), "--serve", "--bind", bind, "--port", str(port)],
        stdout=log,
        stderr=log,
        stdin=subprocess.DEVNULL,
        creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
        close_fds=False,
    )
    for _ in range(60):
        time.sleep(0.05)
        state = load_state()
        if state and state.get("pid") == proc.pid and health_ok(state):
            return state
        if proc.poll() is not None:
            break
    raise SystemExit(f"adjutant: failed to start console (see {log_path()})")


def ensure_server(bind: str, port: int, require_elevated: bool = False) -> dict[str, Any]:
    if require_elevated and not is_elevated():
        raise SystemExit("adjutant: an elevated console requires an elevated process")
    state = load_state()
    if state and health_ok(state):
        if should_replace_server(require_elevated, bool(state.get("elevated"))):
            stop_server(quiet=True)
        else:
            return state
    elif state:
        clear_state()
    return start_daemon(bind, port)


def serve_main(bind: str, port: int) -> None:
    token = secrets.token_urlsafe(18)
    server = ConsoleServer(bind, port, token)

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    def _shutdown(*_args: object) -> None:
        for sess in list(server.sessions.values()):
            server._reap(sess)
        loop.call_soon_threadsafe(loop.stop)

    try:
        signal.signal(signal.SIGTERM, _shutdown)
        signal.signal(signal.SIGINT, _shutdown)
    except (OSError, ValueError):
        pass

    loop.run_until_complete(server.start())
    print(f"adjutant: listening on http://{server.bind}:{server.port}", flush=True)
    try:
        loop.run_until_complete(server.serve_forever())
    except (KeyboardInterrupt, RuntimeError):
        pass
    finally:
        for sess in list(server.sessions.values()):
            server._reap(sess)
        clear_state()


def build_argv(shell: bool, agent_args: list[str]) -> tuple[list[str], str]:
    if shell:
        return default_shell(), "SHELL"
    if load_agent_provider() == PROVIDER_FREEBUFF:
        cmd = provider_command(PROVIDER_FREEBUFF)
        if cmd:
            argv, mode = cmd
            return [*argv, *agent_args], mode
    agent = agent_path()
    if not agent:
        raise SystemExit(
            "adjutant: Grok Build is not installed.\n"
            "Install grok first, then re-run adjutant.\n"
            "Expected %USERPROFILE%\\.grok\\bin\\agent.exe or 'agent' on PATH."
        )
    return [agent, *agent_args], "AGENT"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="adjutant",
        description="Launch Grok Build inside the Adjutant web console (Windows).",
    )
    p.add_argument("--tui", action="store_true", help="classic terminal, no web UI")
    p.add_argument("--web", action="store_true", help="force the web console")
    p.add_argument("--shell", action="store_true", help="open a shell instead of grok")
    p.add_argument(
        "--elevated",
        action="store_true",
        help="UAC-elevate adjutant and Grok (admin token; do not reuse an unelevated console)",
    )
    p.add_argument("--stop", action="store_true", help="stop the background console")
    p.add_argument("--status", action="store_true", help="print console status")
    p.add_argument("--version", action="store_true", help="print version and exit")
    p.add_argument("--no-browser", action="store_true", help="do not open a window")
    p.add_argument(
        "--imagine",
        action="store_true",
        help="open grok.com/imagine (official 4-up picker) instead of the console",
    )
    p.add_argument(
        "--grok-web",
        action="store_true",
        help="open grok.com chat instead of the console",
    )
    p.add_argument("--serve", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--bind", default=BIND_DEFAULT)
    p.add_argument("--port", type=int, default=PORT_DEFAULT)
    p.add_argument(
        "agent_args",
        nargs=argparse.REMAINDER,
        help="arguments forwarded to grok/agent",
    )
    return p.parse_args(argv)


def main() -> None:
    args = parse_args()
    rest = list(args.agent_args or [])
    if rest[:1] == ["--"]:
        rest = rest[1:]

    if args.serve:
        serve_main(args.bind, args.port)
        return
    if args.version:
        ver_path = HERE / "VERSION"
        ver = ver_path.read_text(encoding="utf-8").strip() if ver_path.is_file() else "0.2.8-windows"
        print(f"adjutant-ui {ver}")
        return
    if should_relaunch_elevated(args.elevated, is_elevated()):
        relaunch_elevated(sys.argv[1:], show=bool(args.tui))
        return
    if args.stop:
        stop_server()
        return
    if args.status:
        state = load_state()
        if state and health_ok(state):
            el = "elevated" if state.get("elevated") else "unelevated"
            print(
                f"online  pid={state['pid']}  {el}  http://{state['bind']}:{state['port']}"
            )
        else:
            print("offline")
        return
    if args.imagine:
        url = "https://grok.com/imagine"
        open_browser(url)
        print("IMAGINE  " + url)
        return
    if args.grok_web:
        url = "https://grok.com"
        open_browser(url)
        print("GROK  " + url)
        return

    use_tui = args.tui
    if use_tui:
        if args.shell:
            sh = default_shell()
            os.execv(sh[0], sh)
        run_tui(rest)
        return

    argv, mode = build_argv(args.shell, rest)
    require_elevated = args.elevated or is_elevated()
    state = ensure_server(args.bind, args.port, require_elevated=require_elevated)
    cwd = os.getcwd()
    alpha = post_session(state, cwd, argv, mode)
    beta = post_session(state, cwd, argv, mode)
    omega = post_session(state, cwd, argv, mode)
    url = (
        f"http://{state['bind']}:{state['port']}/"
        f"?s={alpha['id']}&alpha={alpha['id']}&beta={beta['id']}&omega={omega['id']}"
    )
    if not args.no_browser:
        open_browser(url)
    el = "ELEVATED" if is_elevated() or state.get("elevated") else "UNELEVATED"
    print(f"ADJUTANT ONLINE  {el}")
    print(url)
    print("adjutant --stop   to shut down the console")
    print("adjutant --elevated   to UAC-elevate adjutant and Grok")


if __name__ == "__main__":
    main()
