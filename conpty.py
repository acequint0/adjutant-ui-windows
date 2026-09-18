"""Windows ConPTY (pseudoconsole) for Adjutant UI.

Replaces Unix pty.fork / termios TIOCSWINSZ. Stdlib + ctypes only.
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import threading
from ctypes import wintypes
from typing import Callable

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

HPCON = wintypes.HANDLE
PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE = 0x00020016
EXTENDED_STARTUPINFO_PRESENT = 0x00080000
CREATE_UNICODE_ENVIRONMENT = 0x00000400
HANDLE_FLAG_INHERIT = 0x00000001
STARTF_USESTDHANDLES = 0x00000100
STILL_ACTIVE = 259
ERROR_BROKEN_PIPE = 109
ERROR_NO_DATA = 232


class SECURITY_ATTRIBUTES(ctypes.Structure):
    _fields_ = [
        ("nLength", wintypes.DWORD),
        ("lpSecurityDescriptor", wintypes.LPVOID),
        ("bInheritHandle", wintypes.BOOL),
    ]


class STARTUPINFOW(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR),
        ("lpTitle", wintypes.LPWSTR),
        ("dwX", wintypes.DWORD),
        ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD),
        ("dwYSize", wintypes.DWORD),
        ("dwXCountChars", wintypes.DWORD),
        ("dwYCountChars", wintypes.DWORD),
        ("dwFillAttribute", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD),
        ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.POINTER(wintypes.BYTE)),
        ("hStdInput", wintypes.HANDLE),
        ("hStdOutput", wintypes.HANDLE),
        ("hStdError", wintypes.HANDLE),
    ]


class STARTUPINFOEXW(ctypes.Structure):
    _fields_ = [
        ("StartupInfo", STARTUPINFOW),
        ("lpAttributeList", wintypes.LPVOID),
    ]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("hProcess", wintypes.HANDLE),
        ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD),
        ("dwThreadId", wintypes.DWORD),
    ]


def _err(op: str) -> OSError:
    code = ctypes.get_last_error()
    return OSError(code, f"{op} failed: {ctypes.FormatError(code)} ({code})")


# --- prototypes (64-bit HANDLE safety) --------------------------------------

kernel32.GetProcessHeap.restype = wintypes.HANDLE
kernel32.GetProcessHeap.argtypes = []

kernel32.HeapAlloc.restype = wintypes.LPVOID
kernel32.HeapAlloc.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_size_t]

kernel32.HeapFree.restype = wintypes.BOOL
kernel32.HeapFree.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID]

kernel32.CreatePipe.restype = wintypes.BOOL
kernel32.CreatePipe.argtypes = [
    ctypes.POINTER(wintypes.HANDLE),
    ctypes.POINTER(wintypes.HANDLE),
    ctypes.POINTER(SECURITY_ATTRIBUTES),
    wintypes.DWORD,
]

kernel32.SetHandleInformation.restype = wintypes.BOOL
kernel32.SetHandleInformation.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD]

kernel32.CloseHandle.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

kernel32.ReadFile.restype = wintypes.BOOL
kernel32.ReadFile.argtypes = [
    wintypes.HANDLE,
    wintypes.LPVOID,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    wintypes.LPVOID,
]

kernel32.WriteFile.restype = wintypes.BOOL
kernel32.WriteFile.argtypes = [
    wintypes.HANDLE,
    wintypes.LPCVOID,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    wintypes.LPVOID,
]

def _pack_coord(cols: int, rows: int) -> int:
    """COORD by value: X (cols) in the low word, Y (rows) in the high word.

    ctypes cannot pass the 4-byte COORD struct by value on x64; pack it as UINT32.
    """
    return (int(rows) << 16) | (int(cols) & 0xFFFF)


kernel32.CreatePseudoConsole.restype = ctypes.HRESULT
kernel32.CreatePseudoConsole.argtypes = [
    wintypes.DWORD,  # packed COORD
    wintypes.HANDLE,
    wintypes.HANDLE,
    wintypes.DWORD,
    ctypes.POINTER(HPCON),
]

kernel32.ResizePseudoConsole.restype = ctypes.HRESULT
kernel32.ResizePseudoConsole.argtypes = [HPCON, wintypes.DWORD]

kernel32.ClosePseudoConsole.restype = None
kernel32.ClosePseudoConsole.argtypes = [HPCON]

kernel32.InitializeProcThreadAttributeList.restype = wintypes.BOOL
kernel32.InitializeProcThreadAttributeList.argtypes = [
    wintypes.LPVOID,
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.POINTER(ctypes.c_size_t),
]

kernel32.UpdateProcThreadAttribute.restype = wintypes.BOOL
kernel32.UpdateProcThreadAttribute.argtypes = [
    wintypes.LPVOID,
    wintypes.DWORD,
    ctypes.c_size_t,
    wintypes.LPVOID,
    ctypes.c_size_t,
    wintypes.LPVOID,
    ctypes.POINTER(ctypes.c_size_t),
]

kernel32.DeleteProcThreadAttributeList.restype = None
kernel32.DeleteProcThreadAttributeList.argtypes = [wintypes.LPVOID]

kernel32.CreateProcessW.restype = wintypes.BOOL
kernel32.CreateProcessW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.LPWSTR,
    wintypes.LPVOID,
    wintypes.LPVOID,
    wintypes.BOOL,
    wintypes.DWORD,
    wintypes.LPVOID,
    wintypes.LPCWSTR,
    ctypes.POINTER(STARTUPINFOEXW),
    ctypes.POINTER(PROCESS_INFORMATION),
]

kernel32.TerminateProcess.restype = wintypes.BOOL
kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]

kernel32.GetExitCodeProcess.restype = wintypes.BOOL
kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]

kernel32.WaitForSingleObject.restype = wintypes.DWORD
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]


def _env_block(env: dict[str, str]) -> ctypes.Array[ctypes.c_wchar]:
    parts = [f"{k}={v}" for k, v in env.items()]
    blob = "\0".join(parts) + "\0\0"
    return ctypes.create_unicode_buffer(blob)


def _close(handle: wintypes.HANDLE | int | None) -> None:
    if not handle:
        return
    try:
        kernel32.CloseHandle(wintypes.HANDLE(handle))
    except OSError:
        pass


class ConPTY:
    """One child process attached to a Windows pseudoconsole."""

    def __init__(self) -> None:
        self.hpc: int = 0
        self.h_process: int = 0
        self.h_thread: int = 0
        self.pid: int = 0
        self.input_write: int = 0
        self.output_read: int = 0
        self._attr_list = None
        self._alive = True
        self._write_lock = threading.Lock()
        self._reader: threading.Thread | None = None

    def spawn(
        self,
        argv: list[str],
        cwd: str,
        cols: int,
        rows: int,
        env: dict[str, str] | None = None,
    ) -> None:
        cols = max(2, min(int(cols), 1000))
        rows = max(2, min(int(rows), 500))

        sa = SECURITY_ATTRIBUTES()
        sa.nLength = ctypes.sizeof(SECURITY_ATTRIBUTES)
        sa.lpSecurityDescriptor = None
        sa.bInheritHandle = True

        input_read = wintypes.HANDLE()
        input_write = wintypes.HANDLE()
        output_read = wintypes.HANDLE()
        output_write = wintypes.HANDLE()

        if not kernel32.CreatePipe(ctypes.byref(input_read), ctypes.byref(input_write), ctypes.byref(sa), 0):
            raise _err("CreatePipe(input)")
        if not kernel32.CreatePipe(ctypes.byref(output_read), ctypes.byref(output_write), ctypes.byref(sa), 0):
            _close(input_read.value)
            _close(input_write.value)
            raise _err("CreatePipe(output)")

        kernel32.SetHandleInformation(input_write, HANDLE_FLAG_INHERIT, 0)
        kernel32.SetHandleInformation(output_read, HANDLE_FLAG_INHERIT, 0)

        hpc = HPCON()
        hr = kernel32.CreatePseudoConsole(
            _pack_coord(cols, rows), input_read, output_write, 0, ctypes.byref(hpc)
        )
        _close(input_read.value)
        _close(output_write.value)
        if hr != 0:
            _close(input_write.value)
            _close(output_read.value)
            raise OSError(hr, f"CreatePseudoConsole failed (HRESULT 0x{hr & 0xFFFFFFFF:08X})")

        self.hpc = hpc.value
        self.input_write = input_write.value
        self.output_read = output_read.value

        size = ctypes.c_size_t(0)
        kernel32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))
        heap = kernel32.GetProcessHeap()
        attr = kernel32.HeapAlloc(heap, 0, size.value)
        if not attr:
            self.close()
            raise _err("HeapAlloc(attribute list)")
        self._attr_list = attr
        if not kernel32.InitializeProcThreadAttributeList(attr, 1, 0, ctypes.byref(size)):
            self.close()
            raise _err("InitializeProcThreadAttributeList")

        # The attribute value is the HPCON handle itself (not a pointer to it).
        # See microsoft/terminal samples and UpdateProcThreadAttribute docs.
        if not kernel32.UpdateProcThreadAttribute(
            attr,
            0,
            PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE,
            ctypes.c_void_p(self.hpc),
            ctypes.sizeof(HPCON),
            None,
            None,
        ):
            self.close()
            raise _err("UpdateProcThreadAttribute")

        siex = STARTUPINFOEXW()
        ctypes.memset(ctypes.byref(siex), 0, ctypes.sizeof(siex))
        siex.StartupInfo.cb = ctypes.sizeof(STARTUPINFOEXW)
        # STARTF_USESTDHANDLES with NULL std handles keeps the child from
        # inheriting this process's console; otherwise output bypasses ConPTY.
        siex.StartupInfo.dwFlags = STARTF_USESTDHANDLES
        siex.lpAttributeList = attr

        pi = PROCESS_INFORMATION()
        cmdline = ctypes.create_unicode_buffer(subprocess.list2cmdline(argv))
        env_block = _env_block(env if env is not None else dict(os.environ))
        cwd_w = cwd if cwd else None

        flags = EXTENDED_STARTUPINFO_PRESENT | CREATE_UNICODE_ENVIRONMENT
        if not kernel32.CreateProcessW(
            None,
            cmdline,
            None,
            None,
            False,
            flags,
            ctypes.cast(env_block, wintypes.LPVOID),
            cwd_w,
            ctypes.byref(siex),
            ctypes.byref(pi),
        ):
            self.close()
            raise _err(f"CreateProcessW({argv[0]!r})")

        self.h_process = pi.hProcess
        self.h_thread = pi.hThread
        self.pid = int(pi.dwProcessId)
        _close(self.h_thread)
        self.h_thread = 0

        kernel32.DeleteProcThreadAttributeList(attr)
        kernel32.HeapFree(heap, 0, attr)
        self._attr_list = None

    def start_reader(self, on_data: Callable[[bytes | None], None]) -> None:
        if self._reader is not None:
            return

        def _run() -> None:
            buf = ctypes.create_string_buffer(65536)
            nread = wintypes.DWORD(0)
            handle = wintypes.HANDLE(self.output_read)
            while self._alive:
                nread.value = 0
                ok = kernel32.ReadFile(handle, buf, len(buf), ctypes.byref(nread), None)
                if not ok or nread.value == 0:
                    err = ctypes.get_last_error()
                    if err in (ERROR_BROKEN_PIPE, ERROR_NO_DATA, 0) or not self._alive:
                        break
                    break
                try:
                    on_data(buf.raw[: nread.value])
                except Exception:
                    break
            try:
                on_data(None)
            except Exception:
                pass

        self._reader = threading.Thread(target=_run, name="adjutant-conpty", daemon=True)
        self._reader.start()

    def write(self, data: bytes) -> None:
        if not data or not self._alive or not self.input_write:
            return
        written = wintypes.DWORD(0)
        with self._write_lock:
            handle = wintypes.HANDLE(self.input_write)
            offset = 0
            while offset < len(data):
                chunk = data[offset:]
                ok = kernel32.WriteFile(handle, chunk, len(chunk), ctypes.byref(written), None)
                if not ok:
                    return
                if written.value == 0:
                    return
                offset += written.value

    def resize(self, rows: int, cols: int) -> None:
        if not self.hpc:
            return
        rows = max(2, min(int(rows), 500))
        cols = max(2, min(int(cols), 1000))
        kernel32.ResizePseudoConsole(HPCON(self.hpc), _pack_coord(cols, rows))

    def poll_exit(self) -> int | None:
        if not self.h_process:
            return None
        code = wintypes.DWORD(0)
        if not kernel32.GetExitCodeProcess(wintypes.HANDLE(self.h_process), ctypes.byref(code)):
            return None
        if code.value == STILL_ACTIVE:
            return None
        return int(code.value)

    def close(self) -> None:
        self._alive = False
        if self.hpc:
            try:
                kernel32.ClosePseudoConsole(HPCON(self.hpc))
            except OSError:
                pass
            self.hpc = 0
        if self.h_process:
            if self.poll_exit() is None:
                kernel32.TerminateProcess(wintypes.HANDLE(self.h_process), 1)
            _close(self.h_process)
            self.h_process = 0
        _close(self.input_write)
        self.input_write = 0
        _close(self.output_read)
        self.output_read = 0
        if self._attr_list:
            try:
                heap = kernel32.GetProcessHeap()
                kernel32.DeleteProcThreadAttributeList(self._attr_list)
                kernel32.HeapFree(heap, 0, self._attr_list)
            except OSError:
                pass
            self._attr_list = None
        if self._reader is not None and self._reader is not threading.current_thread():
            self._reader.join(timeout=1.5)
            self._reader = None
