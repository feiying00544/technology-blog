"""Run one explicitly selected producer inside a non-breakaway Windows job."""
import ctypes
from ctypes import wintypes
import ntpath
import os
import re
import subprocess

DEFAULT_PRODUCER_WAIT_SECONDS = 60
MAX_PRODUCER_WAIT_SECONDS = 86400


class _BasicLimit(ctypes.Structure):
    _fields_ = [("process_time", ctypes.c_longlong), ("job_time", ctypes.c_longlong),
                ("flags", wintypes.DWORD), ("min_working_set", ctypes.c_size_t),
                ("max_working_set", ctypes.c_size_t), ("active_limit", wintypes.DWORD),
                ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD),
                ("scheduling", wintypes.DWORD)]


class _IoCounters(ctypes.Structure):
    _fields_ = [(name, ctypes.c_ulonglong) for name in (
        "read_ops", "write_ops", "other_ops", "read_bytes", "write_bytes", "other_bytes")]


class _ExtendedLimit(ctypes.Structure):
    _fields_ = [("basic", _BasicLimit), ("io", _IoCounters),
                ("process_memory", ctypes.c_size_t), ("job_memory", ctypes.c_size_t),
                ("peak_process_memory", ctypes.c_size_t), ("peak_job_memory", ctypes.c_size_t)]


class _Accounting(ctypes.Structure):
    _fields_ = [("user_time", ctypes.c_longlong), ("kernel_time", ctypes.c_longlong),
                ("period_user", ctypes.c_longlong), ("period_kernel", ctypes.c_longlong),
                ("page_faults", wintypes.DWORD), ("total", wintypes.DWORD),
                ("active", wintypes.DWORD), ("terminated", wintypes.DWORD)]


class _Startup(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("reserved", wintypes.LPWSTR), ("desktop", wintypes.LPWSTR),
                ("title", wintypes.LPWSTR), ("x", wintypes.DWORD), ("y", wintypes.DWORD),
                ("x_size", wintypes.DWORD), ("y_size", wintypes.DWORD), ("x_chars", wintypes.DWORD),
                ("y_chars", wintypes.DWORD), ("fill", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("show", wintypes.WORD), ("reserved2_size", wintypes.WORD),
                ("reserved2", ctypes.c_void_p), ("stdin", wintypes.HANDLE),
                ("stdout", wintypes.HANDLE), ("stderr", wintypes.HANDLE)]


class _Process(ctypes.Structure):
    _fields_ = [("process", wintypes.HANDLE), ("thread", wintypes.HANDLE),
                ("pid", wintypes.DWORD), ("tid", wintypes.DWORD)]


class ProducerIncomplete(ValueError):
    """A newly started producer or its descendants may still be running."""

    def __init__(self, message="producer may remain active", producer_pid=None):
        super().__init__(message)
        self.producer_pid = producer_pid


def validate(argv, cwd, wait_seconds=DEFAULT_PRODUCER_WAIT_SECONDS):
    if (not isinstance(argv, (tuple, list)) or not argv or
            any(not isinstance(arg, str) or "\0" in arg for arg in argv) or not argv[0] or
            not isinstance(cwd, str) or not ntpath.isabs(cwd) or
            not re.fullmatch(r"[A-Za-z]:", ntpath.splitdrive(argv[0])[0]) or
            not ntpath.isabs(argv[0]) or ntpath.normpath(argv[0]) != argv[0] or
            type(wait_seconds) is not int or not 1 <= wait_seconds <= MAX_PRODUCER_WAIT_SECONDS):
        raise ValueError("absolute producer executable and cwd required")


def run(argv, cwd, wait_seconds=DEFAULT_PRODUCER_WAIT_SECONDS):
    """Run a short task; refuse handoff if it or its descendants remain active."""
    validate(argv, cwd, wait_seconds)
    if os.name != "nt":
        raise ValueError("Windows required")
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    k.CreateJobObjectW.restype = wintypes.HANDLE
    k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k.SetInformationJobObject.restype = wintypes.BOOL
    k.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                            wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    k.QueryInformationJobObject.restype = wintypes.BOOL
    k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    k.AssignProcessToJobObject.restype = wintypes.BOOL
    k.CreateProcessW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p,
                                 wintypes.BOOL, wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR,
                                 ctypes.POINTER(_Startup), ctypes.POINTER(_Process)]
    k.CreateProcessW.restype = wintypes.BOOL
    k.ResumeThread.argtypes = [wintypes.HANDLE]
    k.ResumeThread.restype = wintypes.DWORD
    k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k.WaitForSingleObject.restype = wintypes.DWORD
    k.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k.GetExitCodeProcess.restype = wintypes.BOOL
    k.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k.TerminateProcess.restype = wintypes.BOOL
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    k.CloseHandle.restype = wintypes.BOOL
    job, process = None, _Process()
    resume_attempted = False
    finished = False
    try:
        job = k.CreateJobObjectW(None, None)
        if not job:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = _ExtendedLimit()
        limits.basic.flags = 0
        if not k.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            raise ctypes.WinError(ctypes.get_last_error())
        startup = _Startup()
        startup.cb = ctypes.sizeof(startup)
        command = ctypes.create_unicode_buffer(subprocess.list2cmdline(argv))
        environment = os.environ.copy()
        environment["TEMP"] = cwd
        environment["TMP"] = cwd
        env_text = "\0".join(f"{key}={value}" for key, value in sorted(environment.items(), key=lambda pair: pair[0].casefold())) + "\0\0"
        env_buffer = ctypes.create_unicode_buffer(env_text)
        if not k.CreateProcessW(argv[0], command, None, None, False, 0x404,
                                ctypes.cast(env_buffer, ctypes.c_void_p), cwd,
                                ctypes.byref(startup), ctypes.byref(process)):
            raise ctypes.WinError(ctypes.get_last_error())
        if not k.AssignProcessToJobObject(job, process.process):
            raise ctypes.WinError(ctypes.get_last_error())
        resume_attempted = True
        if k.ResumeThread(process.thread) != 1:
            raise ValueError("producer thread did not resume")
        if k.WaitForSingleObject(process.process, wait_seconds * 1000) != 0:
            raise ProducerIncomplete("producer did not finish within the wait limit")
        exit_code = wintypes.DWORD()
        if not k.GetExitCodeProcess(process.process, ctypes.byref(exit_code)):
            raise ctypes.WinError(ctypes.get_last_error())
        info = _Accounting()
        if not k.QueryInformationJobObject(job, 1, ctypes.byref(info), ctypes.sizeof(info), None):
            raise ctypes.WinError(ctypes.get_last_error())
        if info.active:
            raise ProducerIncomplete("producer descendants remain active")
        finished = True
        if exit_code.value:
            raise ValueError("producer exited unsuccessfully")
    except BaseException as error:
        if process.process and not finished:
            if not resume_attempted and k.TerminateProcess(process.process, 1):
                finished = k.WaitForSingleObject(process.process, 10000) == 0
            if finished:
                raise
            raise ProducerIncomplete("producer or descendants may remain active", process.pid) from error
        raise
    finally:
        if process.thread:
            k.CloseHandle(process.thread)
        if process.process:
            k.CloseHandle(process.process)
        if job:
            k.CloseHandle(job)
