# Adjutant UI 0.2.8 (Windows)

**A.UI** is the short name for Adjutant UI in docs and prompts. The two names are the same product.

Windows fork of [acequint0/adjutant-ui](https://github.com/acequint0/adjutant-ui) (Linux / Kali). This tree is the Windows port: ConPTY, `adjutant --elevated`, and Grok Build on `%USERPROFILE%\.grok\bin`. `adjutant` opens a local browser window that wraps the Grok TUI in a terminal emulator.

| Variant | Repo |
|---|---|
| Windows | https://github.com/acequint0/adjutant-ui-windows |
| Linux | https://github.com/acequint0/adjutant-ui |

This folder is the local Windows build. The Linux original stays Kali/Debian-only (Unix PTY, sudoers, Super+T). This port keeps the same HUD, ALPHA / BETA / OMEGA tabs, Imagine / Grok buttons, and llamafile wrap, and swaps the OS-specific pieces:

| Linux original | Windows port |
|---|---|
| `pty.fork` + `TIOCSWINSZ` | Windows ConPTY (`CreatePseudoConsole`) |
| `~/.grok/bin/agent` | `%USERPROFILE%\.grok\bin\agent.exe` |
| NOPASSWD sudoers toggle | Windows 11 `sudo.exe` enable/disable (inline mode) |
| Super+T | Ctrl+Alt+A (Win+T is the taskbar) |
| `paplay` / `aplay` boot clip | no boot audio |
| `xdg-open` / Chrome | Chrome or Edge `--app=` window |
| `$SHELL` | `pwsh` / `powershell` / `cmd` |
| `~/llamafile-pentest/run.sh` | `run.bat` / `run.ps1` / `*.llamafile.exe` |
| `~/.local/state/adjutant-ui` | `%LOCALAPPDATA%\adjutant-ui` |

Requires Grok Build for the agent console (`%USERPROFILE%\.grok\bin\agent.exe`). `adjutant --shell` works without it. Python 3.10+ on PATH is required. No extra pip packages.

Binds to `127.0.0.1` only.

## Install

From this folder:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

No admin needed. The installer only installs **0.2.8-windows**. It prepends this folder to your **user** PATH, writes Start Menu + Desktop shortcuts, and binds **Ctrl+Alt+A**.

In an interactive window it asks whether to also install the freebuff agent. `-Freebuff` installs it (`npm install -g freebuff`) without asking. `-NoFreebuff` skips it. Node.js npm has to be on PATH for that install. Re-run this script to update the shortcuts for this same version.

In-place is the default. To copy into LocalAppData instead:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1 -Prefix "$env:LOCALAPPDATA\adjutant-ui"
powershell -ExecutionPolicy Bypass -File .\install.ps1 -Freebuff
```

Run without installing:

```powershell
.\adjutant.cmd
.\adjutant.cmd --shell
```

## Use

```
adjutant              # web console (Grok Build)
adjutant --elevated   # UAC-elevate adjutant AND Grok (admin token)
adjutant --imagine    # official Imagine UI on grok.com
adjutant --grok-web   # grok.com chat
adjutant --tui        # classic terminal (no web UI)
adjutant --shell      # web console running PowerShell
adjutant --stop       # shut down the background console
adjutant --status
adjutant --version
```

`adjutant --elevated` prompts UAC if this process is not already admin, then starts (or replaces) the background console so **both Adjutant and Grok run elevated**. If you already opened an Administrator PowerShell and type `adjutant`, the same rule applies: it will not attach to an existing unelevated console. That was why Grok kept reporting “session is not elevated” — the web UI reused a leftover unelevated daemon.

Extra arguments are forwarded to Grok: `adjutant -c`, `adjutant -- "fix the bug"`.

The console header has **IMAGINE** and **GROK** buttons. The console has three Grok terminals behind **ALPHA**, **BETA**, and **OMEGA** tabs. Each tab is its own session.

The footer **SUDO** switch enables or disables Windows 11 `sudo` (inline / `normal` mode). Turning it **on** needs an elevated Adjutant (Run as administrator) because the setting lives in HKLM. Turning it **off** from an already-elevated console does not prompt again. This is the Windows analogue of the Linux NOPASSWD toggle — it does **not** disable UAC, and it does not grant passwordless admin to the whole machine.

The footer **LLAMAFILE** button starts `%USERPROFILE%\llamafile-pentest\run.bat` (or `run.ps1` / `*.llamafile.exe`) if nothing is listening on `127.0.0.1:8080`, flips the console green, and wraps that UI. Override with `ADJUTANT_LLAMAFILE` / `ADJUTANT_LLAMAFILE_ROOT`.

The header shows the weekly Grok Build allowance that is still left. xAI reports that pool as a percent. The meter counts it down from the tokens this PC recorded in the current window.

The footer **Coding agent** button sits beside LLAMAFILE. It opens two choices. **Grok (adjutant)** is the default and keeps this red console around Grok Build. **Adjutant FB** turns the console blue and wraps the `freebuff` CLI in the same terminal sessions. Install can add that agent up front with `-Freebuff`. If it is still missing, the first Adjutant FB selection runs `npm install -g freebuff`. Later launches remember the choice. Override the binary with `ADJUTANT_FREEBUFF`.

## Uninstall

```powershell
powershell -ExecutionPolicy Bypass -File .\uninstall.ps1
```

That removes PATH + shortcuts. Delete this folder if you want the files gone. Grok Build is left installed.

## Layout

```
adjutant-ui/
  adjutant.cmd      launcher
  adjutant-ui.cmd   Start Menu / hotkey launcher
  server.py         localhost HTTP + WebSocket console
  conpty.py         Windows pseudoconsole
  www/              HUD, xterm.js, fonts
  install.ps1
  uninstall.ps1
```
