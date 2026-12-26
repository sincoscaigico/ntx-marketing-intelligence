"""Native OS Resource & System Metrics Collector (M6.3D — Zero Third-Party Installs).

Uses native Win32 APIs via `ctypes` (`GetSystemTimes`, `GetProcessTimes`,
`K32GetProcessMemoryInfo` with 64-bit `HANDLE`, `GlobalMemoryStatusEx`,
`GetProcessIoCounters`) and `shutil.disk_usage`. Any metric unavailable on a host
is explicitly returned as `"UNAVAILABLE"` with a reason — never fabricated.
"""

from __future__ import annotations

import ctypes
from dataclasses import asdict, dataclass
import os
from pathlib import Path
import shutil
import time
from typing import Any


@dataclass(frozen=True)
class CpuTimesSnapshot:
    wall_s: float
    proc_cpu_s: float
    sys_idle_100ns: int | None
    sys_kernel_100ns: int | None
    sys_user_100ns: int | None


@dataclass(frozen=True)
class SystemMetricsSnapshot:
    platform: str
    logical_cpus: int | None
    host_cpu_pct: float | str
    process_cpu_s: float
    process_rss_mb: float | str
    process_peak_rss_mb: float | str
    host_total_memory_gb: float | str
    host_available_memory_gb: float | str
    host_memory_load_pct: float | str
    disk_path: str
    disk_free_gb: float | str
    disk_used_pct: float | str
    process_io_read_ops_delta: int | str
    process_io_write_ops_delta: int | str
    process_io_read_kb_delta: float | str
    process_io_write_kb_delta: float | str
    unavailable_reasons: dict[str, str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _setup_win32_apis():
    if os.name != "nt":
        return None
    import ctypes.wintypes as wt

    k32 = ctypes.windll.kernel32
    k32.GetCurrentProcess.restype = wt.HANDLE

    class FILETIME(ctypes.Structure):
        _fields_ = [("dwLowDateTime", wt.DWORD), ("dwHighDateTime", wt.DWORD)]

    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", wt.DWORD),
            ("dwMemoryLoad", wt.DWORD),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("cb", wt.DWORD),
            ("PageFaultCount", wt.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    class IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_ulonglong),
            ("WriteOperationCount", ctypes.c_ulonglong),
            ("OtherOperationCount", ctypes.c_ulonglong),
            ("ReadTransferCount", ctypes.c_ulonglong),
            ("WriteTransferCount", ctypes.c_ulonglong),
            ("OtherTransferCount", ctypes.c_ulonglong),
        ]

    k32.GetSystemTimes.argtypes = [
        ctypes.POINTER(FILETIME),
        ctypes.POINTER(FILETIME),
        ctypes.POINTER(FILETIME),
    ]
    k32.GetSystemTimes.restype = wt.BOOL
    k32.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(MEMORYSTATUSEX)]
    k32.GlobalMemoryStatusEx.restype = wt.BOOL
    k32.K32GetProcessMemoryInfo.argtypes = [
        wt.HANDLE,
        ctypes.POINTER(PROCESS_MEMORY_COUNTERS),
        wt.DWORD,
    ]
    k32.K32GetProcessMemoryInfo.restype = wt.BOOL
    k32.GetProcessIoCounters.argtypes = [wt.HANDLE, ctypes.POINTER(IO_COUNTERS)]
    k32.GetProcessIoCounters.restype = wt.BOOL
    return k32, FILETIME, MEMORYSTATUSEX, PROCESS_MEMORY_COUNTERS, IO_COUNTERS


_WIN32 = _setup_win32_apis()


def _ft_to_int(ft: Any) -> int:
    return (int(ft.dwHighDateTime) << 32) | int(ft.dwLowDateTime)


def _sample_io_counters() -> tuple[int, int, int, int] | None:
    if _WIN32 is None:
        return None
    k32, _, _, _, IO_COUNTERS = _WIN32
    ioc = IO_COUNTERS()
    if not k32.GetProcessIoCounters(k32.GetCurrentProcess(), ctypes.byref(ioc)):
        return None
    return (
        int(ioc.ReadOperationCount),
        int(ioc.WriteOperationCount),
        int(ioc.ReadTransferCount),
        int(ioc.WriteTransferCount),
    )


def _sample_cpu_times() -> CpuTimesSnapshot:
    now_w = time.perf_counter()
    now_p = time.process_time()
    if _WIN32 is None:
        return CpuTimesSnapshot(now_w, now_p, None, None, None)
    k32, FILETIME, _, _, _ = _WIN32
    idle, kern, user = FILETIME(), FILETIME(), FILETIME()
    if not k32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user)):
        return CpuTimesSnapshot(now_w, now_p, None, None, None)
    return CpuTimesSnapshot(now_w, now_p, _ft_to_int(idle), _ft_to_int(kern), _ft_to_int(user))


class SystemMetricsCollector:
    """Capture start/stop deltas for host CPU, process CPU/RSS/I/O, host RAM, and disk usage."""

    def __init__(self, disk_path: Path | str | None = None) -> None:
        self._disk_path = str(disk_path or Path(os.environ.get("TEMP", ".")).resolve())
        self._start_cpu: CpuTimesSnapshot | None = None
        self._start_io: tuple[int, int, int, int] | None = None

    def start(self) -> None:
        self._start_cpu = _sample_cpu_times()
        self._start_io = _sample_io_counters()

    def stop(self) -> SystemMetricsSnapshot:
        end_cpu = _sample_cpu_times()
        end_io = _sample_io_counters()
        start_cpu = self._start_cpu or end_cpu
        unavailable: dict[str, str] = {}

        # Host CPU %
        host_cpu_pct: float | str = "UNAVAILABLE"
        if (
            start_cpu.sys_idle_100ns is not None
            and end_cpu.sys_idle_100ns is not None
            and start_cpu.sys_kernel_100ns is not None
            and end_cpu.sys_kernel_100ns is not None
            and start_cpu.sys_user_100ns is not None
            and end_cpu.sys_user_100ns is not None
        ):
            d_idle = end_cpu.sys_idle_100ns - start_cpu.sys_idle_100ns
            d_tot = (end_cpu.sys_kernel_100ns - start_cpu.sys_kernel_100ns) + (
                end_cpu.sys_user_100ns - start_cpu.sys_user_100ns
            )
            if d_tot > 0:
                host_cpu_pct = round(max(0.0, min(100.0, 100.0 * (1.0 - d_idle / d_tot))), 2)
            else:
                unavailable["host_cpu_pct"] = "Elapsed sampling window too short for GetSystemTimes delta"
        else:
            unavailable["host_cpu_pct"] = "Native GetSystemTimes API unavailable on this platform"

        proc_cpu_s = round(max(0.0, end_cpu.proc_cpu_s - start_cpu.proc_cpu_s), 4)

        # Process memory & Host memory
        rss_mb: float | str = "UNAVAILABLE"
        peak_rss_mb: float | str = "UNAVAILABLE"
        host_total_gb: float | str = "UNAVAILABLE"
        host_avail_gb: float | str = "UNAVAILABLE"
        host_mem_load: float | str = "UNAVAILABLE"

        if _WIN32 is not None:
            k32, _, MEMORYSTATUSEX, PROCESS_MEMORY_COUNTERS, _ = _WIN32
            pmc = PROCESS_MEMORY_COUNTERS()
            pmc.cb = ctypes.sizeof(pmc)
            if k32.K32GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
                rss_mb = round(pmc.WorkingSetSize / (1024**2), 2)
                peak_rss_mb = round(pmc.PeakWorkingSetSize / (1024**2), 2)
            else:
                unavailable["process_rss_mb"] = "K32GetProcessMemoryInfo call failed"

            ms = MEMORYSTATUSEX()
            ms.dwLength = ctypes.sizeof(ms)
            if k32.GlobalMemoryStatusEx(ctypes.byref(ms)):
                host_total_gb = round(ms.ullTotalPhys / (1024**3), 2)
                host_avail_gb = round(ms.ullAvailPhys / (1024**3), 2)
                host_mem_load = float(ms.dwMemoryLoad)
            else:
                unavailable["host_memory"] = "GlobalMemoryStatusEx call failed"
        else:
            unavailable["process_rss_mb"] = "Non-Windows platform without psutil"
            unavailable["host_memory"] = "Non-Windows platform without psutil"

        # Process I/O deltas
        io_r_ops: int | str = "UNAVAILABLE"
        io_w_ops: int | str = "UNAVAILABLE"
        io_r_kb: float | str = "UNAVAILABLE"
        io_w_kb: float | str = "UNAVAILABLE"
        if self._start_io is not None and end_io is not None:
            io_r_ops = max(0, end_io[0] - self._start_io[0])
            io_w_ops = max(0, end_io[1] - self._start_io[1])
            io_r_kb = round(max(0, end_io[2] - self._start_io[2]) / 1024.0, 2)
            io_w_kb = round(max(0, end_io[3] - self._start_io[3]) / 1024.0, 2)
        else:
            unavailable["process_io"] = "Native GetProcessIoCounters unavailable on this platform"

        # Disk usage
        disk_free_gb: float | str = "UNAVAILABLE"
        disk_used_pct: float | str = "UNAVAILABLE"
        try:
            du = shutil.disk_usage(self._disk_path)
            disk_free_gb = round(du.free / (1024**3), 2)
            disk_used_pct = round(100.0 * (du.used / du.total), 2) if du.total > 0 else 0.0
        except OSError as exc:
            unavailable["disk_usage"] = str(exc)

        return SystemMetricsSnapshot(
            platform=os.name,
            logical_cpus=os.cpu_count(),
            host_cpu_pct=host_cpu_pct,
            process_cpu_s=proc_cpu_s,
            process_rss_mb=rss_mb,
            process_peak_rss_mb=peak_rss_mb,
            host_total_memory_gb=host_total_gb,
            host_available_memory_gb=host_avail_gb,
            host_memory_load_pct=host_mem_load,
            disk_path=self._disk_path,
            disk_free_gb=disk_free_gb,
            disk_used_pct=disk_used_pct,
            process_io_read_ops_delta=io_r_ops,
            process_io_write_ops_delta=io_w_ops,
            process_io_read_kb_delta=io_r_kb,
            process_io_write_kb_delta=io_w_kb,
            unavailable_reasons=unavailable,
        )


__all__ = ["CpuTimesSnapshot", "SystemMetricsCollector", "SystemMetricsSnapshot"]
