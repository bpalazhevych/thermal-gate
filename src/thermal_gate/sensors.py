"""Temperature, load and memory readings. Every value that could not be read is None, never 0."""
from __future__ import annotations

import ctypes
import os
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass, field

from . import _pdh

ZONE = r"\Thermal Zone Information(*)\High Precision Temperature"  # tenths of a kelvin
CPU_LOAD = r"\Processor(_Total)\% Processor Time"
PROCESS_CPU = r"\Process V2(*)\% Processor Time"  # Windows 11 / Server 2022: instances are "name:pid"
GPU_ENGINE = r"\GPU Engine(*)\Utilization Percentage"

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_PROC_RE = re.compile(r"^(.*):(\d+)$")
_ENGINE_RE = re.compile(r"pid_(\d+)_(luid_[0-9a-fx_]+?_phys_\d+_eng_\d+)_engtype_", re.I)
_NOT_A_PROCESS = {"_total", "idle"}


@dataclass(frozen=True)
class Reading:
    """One look at the machine. `cpu_temp` is the hottest ACPI thermal zone, not the CPU package sensor."""
    cpu_temp: float | None = None
    gpu_temp: float | None = None
    ram_used: float | None = None
    cpu_load: float | None = None
    gpu_load: float | None = None

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class ProcessLoad:
    pid: int
    name: str
    cpu: float | None = None  # % of the whole CPU
    gpu: float | None = None  # % of its busiest GPU engine
    engines: dict = field(default_factory=dict, repr=False, compare=False)


def zones_to_celsius(rows) -> float | None:
    """Hottest plausible zone. Firmware sometimes reports constants such as 0 K; those are dropped."""
    temps = [v / 10 - 273.15 for _name, v in rows or ()]
    temps = [t for t in temps if 5 < t < 120]
    return round(max(temps), 1) if temps else None


def cpu_zone_temp() -> float | None:
    """Hottest ACPI thermal zone in °C, without admin rights. None if the firmware exposes no usable zone."""
    return zones_to_celsius(_pdh.read([ZONE])[0])


def _nvidia_smi() -> str | None:
    """A full path only: a bare name would let Windows run nvidia-smi.exe from the current directory."""
    if os.name == "nt":
        known = os.path.join(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32", "nvidia-smi.exe")
        if os.path.isfile(known):
            return known
    found = shutil.which("nvidia-smi")
    if not found or (os.name == "nt" and os.path.dirname(os.path.abspath(found)) == os.getcwd()):
        return None
    return os.path.abspath(found)


def parse_nvidia_smi(text: str) -> list:
    """CSV rows "name, temperature, load, used MiB, total MiB" -> dicts. "[N/A]" fields become None."""
    def number(s):
        try:
            return float(s)
        except ValueError:
            return None

    out = []
    for line in text.strip().splitlines():
        parts = [x.strip() for x in line.rsplit(",", 4)]
        if len(parts) == 5:
            temp, load, used, total = map(number, parts[1:])
            mem = round(100 * used / total, 1) if used is not None and total else None
            out.append({"name": parts[0], "temp": temp, "load": load, "memory_used": mem})
    return out


def nvidia_gpus(timeout=5.0) -> list:
    """NVIDIA GPUs as reported by nvidia-smi; an empty list when there are none or the tool failed."""
    exe = _nvidia_smi()
    if not exe:
        return []
    try:
        r = subprocess.run([exe, "--query-gpu=name,temperature.gpu,utilization.gpu,memory.used,memory.total",
                            "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=timeout,
                           creationflags=_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return []
    return parse_nvidia_smi(r.stdout) if r.returncode == 0 else []


class _MemoryStatus(ctypes.Structure):  # MEMORYSTATUSEX
    _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [
        (n, ctypes.c_uint64) for n in ("total", "avail", "page_total", "page_avail", "virt_total", "virt_avail", "ext")]


def parse_meminfo(text: str) -> float | None:
    kb = {m[1]: int(m[2]) for m in re.finditer(r"^(\w+):\s+(\d+) kB", text, re.M)}
    if not kb.get("MemTotal") or "MemAvailable" not in kb:
        return None
    return round(100 * (1 - kb["MemAvailable"] / kb["MemTotal"]), 1)


def ram_used() -> float | None:
    """Physical memory in use, %. Windows and Linux."""
    if os.name == "nt":
        s = _MemoryStatus()
        s.length = ctypes.sizeof(s)
        return float(s.load) if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)) else None
    try:
        with open("/proc/meminfo", encoding="ascii") as f:
            return parse_meminfo(f.read())
    except OSError:
        return None


def _hottest(values):
    values = [v for v in values if v is not None]
    return max(values) if values else None


def read_all(interval=0.3) -> Reading:
    """All readings. Takes about `interval` seconds plus one nvidia-smi call."""
    zones, load = _pdh.read([ZONE, CPU_LOAD], interval=interval)
    gpus = nvidia_gpus()
    return Reading(cpu_temp=zones_to_celsius(zones), gpu_temp=_hottest(g["temp"] for g in gpus), ram_used=ram_used(),
                   cpu_load=round(min(100.0, load[0][1]), 1) if load else None,
                   gpu_load=_hottest(g["load"] for g in gpus))


def decode_cpu(rows, cores) -> dict | None:
    """Process V2 rows -> {pid: (name, % of the whole CPU)}. None when nothing could be decoded."""
    out = {}
    for name, value in rows or ():
        m = _PROC_RE.match(name)
        if m and int(m[2]) > 0 and m[1].lower() not in _NOT_A_PROCESS:
            out[int(m[2])] = (m[1], value / max(1, cores))
    return out or None


def decode_gpu(rows) -> dict | None:
    """GPU Engine rows -> {pid: {engine id: %}}. Adapters and engines stay apart."""
    out = {}
    for name, value in rows or ():
        m = _ENGINE_RE.search(name)
        if m:
            engines = out.setdefault(int(m[1]), {})
            engines[m[2]] = engines.get(m[2], 0.0) + value
    return out or None


def busiest_engine(loads) -> float:
    """Load of the busiest single engine used by these processes together, as Task Manager shows it.
    Summing different engines (3D + video decode) would report more than the GPU can do."""
    total = {}
    for engines in loads:
        for engine, value in engines.items():
            total[engine] = total.get(engine, 0.0) + value
    return min(100.0, max(total.values(), default=0.0))


def process_loads(interval=1.0) -> tuple:
    """-> (by_cpu, by_gpu): two lists of ProcessLoad, busiest first. A list is None if its counter is unreadable.

    CPU needs the "Process V2" counters (Windows 11 / Server 2022). GPU works for any vendor.
    """
    cpu_rows, gpu_rows = _pdh.read([PROCESS_CPU, GPU_ENGINE], interval=interval)
    cpu, gpu = decode_cpu(cpu_rows, os.cpu_count() or 1), decode_gpu(gpu_rows)

    def load(pid):
        name, used = (cpu or {}).get(pid, ("?", None))
        engines = (gpu or {}).get(pid, {})
        return ProcessLoad(pid, name, None if used is None else round(used, 1),
                           None if gpu is None else round(busiest_engine([engines]), 1), engines)

    by_cpu = None if cpu is None else sorted(map(load, cpu), key=lambda p: -p.cpu)
    by_gpu = None if gpu is None else sorted((p for p in map(load, gpu) if p.gpu > 0), key=lambda p: -p.gpu)
    return by_cpu, by_gpu
