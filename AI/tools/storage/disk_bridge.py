"""Bounded JSON workbench bridge for the Python read-only disk inspector."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import sys
import threading

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from storage import disk_cli


LIMIT = 8 * 1024 * 1024
CANCELLED = threading.Event()


def execute(request):
    return disk_cli.execute(request, cancelled=CANCELLED.is_set)


def _watch_cancel(done):
    import msvcrt
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    peek = kernel.PeekNamedPipe
    peek.argtypes = (wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD, wintypes.LPVOID,
                     ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID)
    peek.restype = wintypes.BOOL
    handle = msvcrt.get_osfhandle(0)
    pending = bytearray()
    while not done.wait(0.05):
        available = wintypes.DWORD()
        if not peek(handle, None, 0, None, ctypes.byref(available), None):
            return
        if available.value:
            pending.extend(os.read(0, min(available.value, 64)))
            if b"\n" in pending or len(pending) > 64:
                if pending.strip() == b"cancel":
                    CANCELLED.set()
                return


def main():
    done = threading.Event()
    watcher = None
    CANCELLED.clear()
    try:
        raw = bytearray()
        while len(raw) <= 4096:
            chunk = os.read(0, 1)
            if not chunk or chunk == b"\n":
                break
            raw.extend(chunk)
        if len(raw) > 4096:
            raise ValueError("invalid_action")
        request = json.loads(raw.decode("utf-8"))
        if not isinstance(request, dict):
            raise ValueError("invalid_action")
        watcher = threading.Thread(target=_watch_cancel, args=(done,), daemon=True)
        watcher.start()
        result = execute(request)
        output = {"ok": True, "result": result}
        encoded = json.dumps(output, ensure_ascii=True, separators=(",", ":"))
        if len(encoded.encode("utf-8")) > LIMIT:
            raise ValueError("output_limit")
    except Exception as error:
        known = {"unsafe_path", "unavailable", "hash_mismatch", "cancelled", "output_limit", "timeout",
                 "invalid_volume", "invalid_number", "invalid_action", "invalid_policy", "invalid_limit"}
        code = str(error) if str(error) in known else "unavailable"
        encoded = json.dumps({"ok": False, "error": "cancelled" if CANCELLED.is_set() else code},
                             ensure_ascii=True, separators=(",", ":"))
    finally:
        done.set()
        if watcher:
            watcher.join(1)
    print(encoded)


if __name__ == "__main__":
    main()
