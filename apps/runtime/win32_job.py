"""Custodia de cada árbol de procesos mediante un Job Object de Windows."""

import _winapi
import ctypes
import msvcrt
import os
import subprocess
import time
from contextlib import contextmanager
from threading import Lock
from ctypes import wintypes


_KILL_ON_JOB_CLOSE = 0x2000
_LIMIT_ACTIVE_PROCESS = 0x8
_LIMIT_JOB_MEMORY = 0x200
_UI_RESTRICTIONS = 4
# Portapapeles, ventanas ajenas, escritorio, ajustes de pantalla y cierre de sesión de Windows.
_UI_ALL = 0xFF
_EXTENDED_LIMIT_INFORMATION = 9
_BASIC_ACCOUNTING_INFORMATION = 1
_CREATE_SUSPENDED = 0x4
_CREATE_UNICODE_ENVIRONMENT = 0x400
_EXTENDED_STARTUPINFO_PRESENT = 0x80000
_CREATE_NO_WINDOW = 0x08000000
_HANDLE_LIST = 0x00020002
_JOB_LIST = 0x0002000D
# PROCESS_TERMINATE | PROCESS_SET_QUOTA | PROCESS_QUERY_INFORMATION | SYNCHRONIZE
_CUSTODY_ACCESS = 0x0001 | 0x0100 | 0x0400 | 0x00100000


class _BasicLimits(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _IoCounters(ctypes.Structure):
    _fields_ = [(name, ctypes.c_uint64) for name in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
        "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
    )]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimits),
        ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class _Accounting(ctypes.Structure):
    _fields_ = [
        *((name, ctypes.c_int64) for name in (
            "TotalUserTime", "TotalKernelTime", "ThisPeriodTotalUserTime", "ThisPeriodTotalKernelTime",
        )),
        *((name, wintypes.DWORD) for name in (
            "TotalPageFaultCount", "TotalProcesses", "ActiveProcesses", "TotalTerminatedProcesses",
        )),
    ]


class _StartupInfo(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR), ("lpTitle", wintypes.LPWSTR),
        *((name, wintypes.DWORD) for name in (
            "dwX", "dwY", "dwXSize", "dwYSize", "dwXCountChars", "dwYCountChars", "dwFillAttribute", "dwFlags",
        )),
        ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.c_void_p), ("hStdInput", wintypes.HANDLE),
        ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE),
    ]


class _StartupInfoEx(ctypes.Structure):
    _fields_ = [("StartupInfo", _StartupInfo), ("AttributeList", ctypes.c_void_p)]


class _ProcessInfo(ctypes.Structure):
    _fields_ = [
        ("process", wintypes.HANDLE), ("thread", wintypes.HANDLE),
        ("pid", wintypes.DWORD), ("tid", wintypes.DWORD),
    ]


_kernel = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
_kernel.CreateJobObjectW.restype = wintypes.HANDLE
_kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
_kernel.SetInformationJobObject.restype = wintypes.BOOL
_kernel.QueryInformationJobObject.argtypes = [
    wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
]
_kernel.QueryInformationJobObject.restype = wintypes.BOOL
_kernel.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
_kernel.TerminateJobObject.restype = wintypes.BOOL
_kernel.ResumeThread.argtypes = [wintypes.HANDLE]
_kernel.ResumeThread.restype = wintypes.DWORD
_kernel.InitializeProcThreadAttributeList.argtypes = [
    ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_size_t),
]
_kernel.InitializeProcThreadAttributeList.restype = wintypes.BOOL
_kernel.UpdateProcThreadAttribute.argtypes = [
    ctypes.c_void_p, wintypes.DWORD, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t,
    ctypes.c_void_p, ctypes.c_void_p,
]
_kernel.UpdateProcThreadAttribute.restype = wintypes.BOOL
_kernel.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
_kernel.DeleteProcThreadAttributeList.restype = None
_kernel.CreateProcessW.argtypes = [
    wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p,
    wintypes.BOOL, wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR,
    ctypes.POINTER(_StartupInfoEx), ctypes.POINTER(_ProcessInfo),
]
_kernel.CreateProcessW.restype = wintypes.BOOL
_kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel.OpenProcess.restype = wintypes.HANDLE
_kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
_kernel.AssignProcessToJobObject.restype = wintypes.BOOL


def _new_job(limits=None):
    job = _kernel.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    extended = _ExtendedLimits()
    basic = extended.BasicLimitInformation
    basic.LimitFlags = _KILL_ON_JOB_CLOSE
    settings = [(_EXTENDED_LIMIT_INFORMATION, extended)]
    if limits:
        basic.LimitFlags |= _LIMIT_ACTIVE_PROCESS | _LIMIT_JOB_MEMORY
        basic.ActiveProcessLimit = limits["processes"]
        extended.JobMemoryLimit = limits["memory"]
        settings.append((_UI_RESTRICTIONS, wintypes.DWORD(_UI_ALL)))
    if not all(
        _kernel.SetInformationJobObject(job, kind, ctypes.byref(value), ctypes.sizeof(value))
        for kind, value in settings
    ):
        error = ctypes.WinError(ctypes.get_last_error())
        _winapi.CloseHandle(job)
        raise error
    return job


def _duplicate(stream):
    parent = _winapi.GetCurrentProcess()
    return _winapi.DuplicateHandle(
        parent, msvcrt.get_osfhandle(stream.fileno()), parent, 0, True, _winapi.DUPLICATE_SAME_ACCESS,
    )


@contextmanager
def _process_attributes(handles, job):
    size = ctypes.c_size_t(0)
    _kernel.InitializeProcThreadAttributeList(None, 2, 0, ctypes.byref(size))
    buffer = ctypes.create_string_buffer(size.value)
    if not _kernel.InitializeProcThreadAttributeList(buffer, 2, 0, ctypes.byref(size)):
        raise ctypes.WinError(ctypes.get_last_error())
    inherited = (wintypes.HANDLE * len(handles))(*handles)
    jobs = (wintypes.HANDLE * 1)(job)
    try:
        for key, values in ((_HANDLE_LIST, inherited), (_JOB_LIST, jobs)):
            if not _kernel.UpdateProcThreadAttribute(buffer, 0, key, values, ctypes.sizeof(values), None, None):
                raise ctypes.WinError(ctypes.get_last_error())
        yield ctypes.addressof(buffer)
    finally:
        _kernel.DeleteProcThreadAttributeList(buffer)


def _create_suspended(argv, cwd, env, output, job):
    with open(os.devnull, "rb") as stdin:
        handles = []
        try:
            handles.append(_duplicate(stdin))
            handles.append(_duplicate(output))
            command = ctypes.create_unicode_buffer(subprocess.list2cmdline(argv))
            environment = ctypes.create_unicode_buffer(
                "\0".join(f"{key}={env[key]}" for key in sorted(env, key=str.casefold)) + "\0\0",
            )
            startup = _StartupInfoEx()
            startup.StartupInfo.cb = ctypes.sizeof(startup)
            startup.StartupInfo.dwFlags = subprocess.STARTF_USESTDHANDLES
            startup.StartupInfo.hStdInput, startup.StartupInfo.hStdOutput = handles
            startup.StartupInfo.hStdError = handles[1]
            process = _ProcessInfo()
            flags = _CREATE_SUSPENDED | _CREATE_UNICODE_ENVIRONMENT | _CREATE_NO_WINDOW | _EXTENDED_STARTUPINFO_PRESENT
            with _process_attributes(handles, job) as attributes:
                startup.AttributeList = attributes
                if not _kernel.CreateProcessW(
                    argv[0], command, None, None, True, flags, environment, str(cwd),
                    ctypes.byref(startup), ctypes.byref(process),
                ):
                    raise ctypes.WinError(ctypes.get_last_error())
            return process
        finally:
            for handle in handles:
                _winapi.CloseHandle(handle)


class JobProcess:
    def __init__(self, argv, cwd, env, output, limits=None):
        self._job = _new_job(limits)
        self._process = None
        try:
            # El árbol nace asignado al Job, incluso si el launcher muere durante CreateProcess.
            info = _create_suspended(argv, cwd, env, output, self._job)
            self._process, self.pid = info.process, info.pid
            try:
                if _kernel.ResumeThread(info.thread) == 0xFFFFFFFF:
                    raise ctypes.WinError(ctypes.get_last_error())
            finally:
                _winapi.CloseHandle(info.thread)
        except BaseException:
            self.close()
            raise

    def poll(self):
        if _winapi.WaitForSingleObject(self._process, 0) == _winapi.WAIT_OBJECT_0:
            return _winapi.GetExitCodeProcess(self._process)
        return None

    def request_stop(self, grace):
        # Los procesos sin consola se terminan como árbol mediante su Job Object.
        self.force_stop()

    def force_stop(self):
        if self._job is not None and not _kernel.TerminateJobObject(self._job, 1):
            raise ctypes.WinError(ctypes.get_last_error())

    def _await_empty_job(self):
        accounting = _Accounting()
        deadline = time.monotonic() + 1
        while time.monotonic() < deadline:
            if not _kernel.QueryInformationJobObject(
                self._job, _BASIC_ACCOUNTING_INFORMATION, ctypes.byref(accounting), ctypes.sizeof(accounting), None,
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            if not accounting.ActiveProcesses:
                return
            time.sleep(0.02)
        raise TimeoutError("Quedaron procesos activos en el Job Object.")

    def close(self):
        try:
            if self._job is not None:
                try:
                    if self._process is not None:
                        self.force_stop()
                        self._await_empty_job()
                finally:
                    _winapi.CloseHandle(self._job)
                    self._job = None
        finally:
            if self._process is not None:
                try:
                    if _winapi.WaitForSingleObject(self._process, 2000) != _winapi.WAIT_OBJECT_0:
                        raise TimeoutError("El proceso del Job Object no terminó.")
                finally:
                    _winapi.CloseHandle(self._process)
                    self._process = None


class JobCustody(JobProcess):
    """Pone bajo un Job Object un proceso que otra API ya creó, como la shell de ConPTY.

    El proceso queda fuera del Job durante el instante que separa su creación de la
    asignación; los procesos que cree después ya nacen dentro y mueren con él.
    """

    def __init__(self, pid):
        self._job = _new_job()
        self._process = None
        self.pid = pid
        try:
            handle = _kernel.OpenProcess(_CUSTODY_ACCESS, False, pid)
            if not handle:
                raise ctypes.WinError(ctypes.get_last_error())
            self._process = handle
            if not _kernel.AssignProcessToJobObject(self._job, handle):
                raise ctypes.WinError(ctypes.get_last_error())
        except BaseException:
            if self._process is not None:
                _winapi.TerminateProcess(self._process, 1)
            self.close()
            raise


class _BasicInformation(ctypes.Structure):
    _fields_ = [
        ("ExitStatus", ctypes.c_long), ("PebBaseAddress", ctypes.c_void_p),
        ("AffinityMask", ctypes.c_size_t), ("BasePriority", ctypes.c_long),
        ("UniqueProcessId", ctypes.c_size_t), ("InheritedFromUniqueProcessId", ctypes.c_size_t),
    ]


_kernel.SetConsoleCtrlHandler.argtypes = [ctypes.c_void_p, wintypes.BOOL]
_kernel.SetConsoleCtrlHandler.restype = wintypes.BOOL
_CTRL_C_LOCK = Lock()


def _ignores_ctrl_c():
    """Leer `ConsoleFlags` de los parámetros del proceso; `None` si no se puede saber."""
    ntdll = ctypes.WinDLL("ntdll")
    query = ntdll.NtQueryInformationProcess
    query.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.ULONG, ctypes.c_void_p]
    query.restype = ctypes.c_long
    info = _BasicInformation()
    if query(_winapi.GetCurrentProcess(), 0, ctypes.byref(info), ctypes.sizeof(info), None) != 0:
        return None
    wide = ctypes.sizeof(ctypes.c_void_p) == 8
    parameters = ctypes.c_void_p.from_address(info.PebBaseAddress + (0x20 if wide else 0x10)).value
    if not parameters:
        return None
    return bool(wintypes.ULONG.from_address(parameters + (0x18 if wide else 0x14)).value & 1)


@contextmanager
def children_receive_ctrl_c():
    """Crear procesos que procesen Ctrl+C aunque este proceso lo ignore.

    Windows hereda a los hijos el atributo «ignorar Ctrl+C». Una shell de ConPTY lo
    necesita activo para que `\\x03` interrumpa el comando en curso.
    """
    with _CTRL_C_LOCK:
        try:
            ignored = _ignores_ctrl_c()
        except (OSError, ValueError):
            ignored = None
        if not ignored:
            yield
            return
        _kernel.SetConsoleCtrlHandler(None, False)
        try:
            yield
        finally:
            _kernel.SetConsoleCtrlHandler(None, True)
