# Adjutant UI (A.UI) — Windows

In docs, README prose, and prompts, **A.UI** means Adjutant UI. Use either name in writing.

Do not rename files, paths, packages, environment variables, or commands. Those stay `adjutant`, `adjutant-ui`, and related identifiers.

This tree is the Windows port. Keep Linux-only APIs (`pty`, `fcntl`, `termios`, sudoers) out of `server.py`.

`adjutant --elevated` must UAC-relaunch if needed and must not attach to an unelevated background console. An Administrator PowerShell running `adjutant` (no flag) has the same rule.
