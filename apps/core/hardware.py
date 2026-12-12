"""Inventario del equipo: procesador, memoria, disco y gráficas, sin instalar librerías de IA.

Las gráficas se consultan con las herramientas de su controlador, cada una en un proceso aparte y
con tiempo límite: un controlador defectuoso no puede bloquear ni cerrar KronCode. Un acelerador
sólo figura como disponible si su herramienta respondió y encontró un dispositivo. Eso confirma el
controlador; que el motor de inferencia sepa usarlo se comprueba al cargar un modelo.
"""

import ctypes
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from functools import lru_cache
from pathlib import Path
from threading import Lock, Thread
from typing import Literal

import psutil
from django.conf import settings
from pydantic import BaseModel, ConfigDict

from .process_env import clean_subprocess_env


PROBE_TIMEOUT = 2.0
# La memoria libre de una gráfica cambia; una herramienta que se cuelga no se repite enseguida.
GPU_TTL = 10
HUNG_TTL = 300
MIB = 2**20

Backend = Literal["cuda", "rocm", "metal", "vulkan"]
# `ok`: hay gráfica. `empty`: respondió sin ninguna útil. `missing`: no está instalada.
ProbeStatus = Literal["ok", "empty", "missing", "timeout", "error"]

_VENDORS = {0x10DE: "nvidia", 0x1002: "amd", 0x8086: "intel", 0x106B: "apple", 0x5143: "qualcomm"}


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class CPUInfo(_Model):
    name: str
    architecture: str
    physical_cores: int
    logical_cores: int
    features: tuple[str, ...]


class GPUInfo(_Model):
    name: str
    vendor: str
    backends: tuple[Backend, ...]
    # Con memoria compartida, la gráfica usa la RAM: no se suma a ella.
    shared_memory: bool = False
    memory_total: int | None = None
    memory_free: int | None = None
    driver_version: str = ""
    pci: str = ""


class HardwareProfile(_Model):
    system: str
    system_version: str
    cpu: CPUInfo
    ram_total: int
    ram_available: int
    disk_free: int | None
    gpus: tuple[GPUInfo, ...]
    probes: dict[Backend, ProbeStatus]

    @property
    def accelerators(self) -> tuple[Backend, ...]:
        """Aceleradores con una gráfica detectada, por orden de preferencia. Vacío: sólo CPU."""
        return tuple(backend for backend in ("cuda", "rocm", "metal", "vulkan")
                     if any(backend in gpu.backends for gpu in self.gpus))


class _Missing(Exception):
    """La herramienta no está instalada."""


# ------------------------------------------------------------------ Herramientas

def _tool(name, *folders):
    """Ruta absoluta de una herramienta. Nunca se busca en la carpeta de trabajo."""
    for folder in (*folders, *clean_subprocess_env()["PATH"].split(os.pathsep)):
        if folder and (found := shutil.which(str(Path(folder) / name))):
            return found
    raise _Missing(name)


def _system_folders():
    if sys.platform == "win32":
        root = Path(os.environ.get("SYSTEMROOT", r"C:\Windows"))
        return (root / "System32",)
    return ("/usr/bin", "/usr/sbin", "/usr/local/bin")


def run_tool(command, *arguments, cwd=None, timeout=None):
    """Salida de una herramienta, con tiempo límite para ella y los procesos que inicie."""
    process = subprocess.Popen(
        [command, *arguments], shell=False, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, env=clean_subprocess_env(), cwd=cwd or Path(command).parent,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        output, _ = process.communicate(timeout=timeout or PROBE_TIMEOUT)
    except subprocess.TimeoutExpired:
        _kill_tree(process)
        raise
    if process.returncode:
        raise subprocess.CalledProcessError(process.returncode, command)
    return output.decode("utf-8", "replace")


def _kill_tree(process):
    try:
        tree = [*psutil.Process(process.pid).children(recursive=True), process]
    except psutil.Error:
        tree = [process]
    for item in tree:
        try:
            item.kill()
        except (psutil.Error, OSError):
            pass


def _run_vulkaninfo():
    """`vulkaninfo` completo tarda lo mismo que `--summary`, que no informa la memoria."""
    command = _tool("vulkaninfo", *_system_folders())
    if sys.platform != "win32":
        return run_tool(command)
    # En Windows, si es el único proceso de su consola, espera sin fin a que alguien la cierre. Con
    # `cmd` comparten una consola oculta. Los argumentos son fijos: la carpeta se pasa aparte.
    return run_tool(_tool("cmd.exe", *_system_folders()), "/d", "/c", "vulkaninfo.exe", cwd=Path(command).parent)


def _pci(domain, bus, device):
    return f"{domain:04x}:{bus:02x}:{device:02x}"


def _parse_pci(text):
    match = re.search(r"([0-9a-f]{4,8}):([0-9a-f]{2}):([0-9a-f]{2})", str(text), re.IGNORECASE)
    return _pci(*(int(part, 16) for part in match.groups())) if match else ""


def _mib(value):
    """MiB a bytes, o None si la herramienta no conoce el dato (`[N/A]`)."""
    match = re.fullmatch(r"\s*(\d+)(?:\.\d+)?\s*", str(value))
    return int(match[1]) * MIB if match else None


# --------------------------------------------------------------------- Sondas

def _probe_cuda():
    output = run_tool(
        _tool("nvidia-smi", *_system_folders()),
        "--query-gpu=name,memory.total,memory.free,driver_version,pci.bus_id", "--format=csv,noheader,nounits")
    gpus = []
    for line in output.splitlines():
        # El nombre es el único campo que podría contener comas.
        fields = [field.strip() for field in line.rsplit(",", 4)]
        if len(fields) != 5:
            continue
        name, total, free, driver, bus = fields
        total = _mib(total)
        gpus.append(GPUInfo(
            name=name, vendor="nvidia", backends=("cuda",), memory_total=total, memory_free=_mib(free),
            # Los equipos con memoria unificada (Grace, Jetson) no informan memoria propia.
            shared_memory=total is None, driver_version=driver, pci=_parse_pci(bus)))
    return gpus


def _probe_rocm():
    if not Path("/dev/kfd").exists():
        # Sin este dispositivo el controlador no admite cálculo, aunque las herramientas respondan.
        raise _Missing("/dev/kfd")
    folders = (*_system_folders(), "/opt/rocm/bin")
    try:
        command = _tool("rocm-smi", *folders)
    except _Missing:
        return _probe_amd_smi(_tool("amd-smi", *folders))
    data = json.loads(run_tool(
        command, "--showproductname", "--showmeminfo", "vram", "--showdriverversion", "--showbus", "--json"))
    driver = str(_lower(data.get("system", {})).get("driver version", ""))
    gpus = []
    for key, values in data.items():
        if not key.startswith("card"):
            continue
        card = _lower(values)  # Las mayúsculas de las claves cambian entre versiones.
        total, used = int(card["vram total memory (b)"]), int(card["vram total used memory (b)"])
        gpus.append(GPUInfo(
            name=str(card.get("card series") or card.get("card model") or "AMD"), vendor="amd", backends=("rocm",),
            memory_total=total, memory_free=max(0, total - used), driver_version=driver,
            pci=_parse_pci(card.get("pci bus", ""))))
    return gpus


def _probe_amd_smi(command):
    static = _amd_list(run_tool(command, "static", "--asic", "--bus", "--driver", "--json"))
    metric = {item["gpu"]: item for item in _amd_list(run_tool(command, "metric", "--mem-usage", "--json"))}
    gpus = []
    for item in static:
        memory = metric[item["gpu"]]["mem_usage"]
        gpus.append(GPUInfo(
            name=str(item["asic"]["market_name"]), vendor="amd", backends=("rocm",),
            memory_total=_mib(memory["total_vram"]["value"]), memory_free=_mib(memory["free_vram"]["value"]),
            driver_version=str(item.get("driver", {}).get("version", "")),
            pci=_parse_pci(item.get("bus", {}).get("bdf", ""))))
    return gpus


def _amd_list(text):
    data = json.loads(text)
    return data["gpu_data"] if isinstance(data, dict) else data


def _lower(values):
    return {str(key).lower(): value for key, value in values.items()}


def _probe_metal():
    data = json.loads(run_tool(_tool("system_profiler", "/usr/sbin"), "SPDisplaysDataType", "-json"))
    gpus = []
    for item in data.get("SPDisplaysDataType", []):
        # macOS 13 y posteriores indican la familia; los anteriores, sólo si hay compatibilidad.
        support = str(item.get("spdisplays_mtlgpufamilysupport") or item.get("spdisplays_metal") or "")
        if support and "notsupported" not in support.lower():
            gpus.append(GPUInfo(
                name=str(item.get("sppci_model", "Apple")), vendor="apple", backends=("metal",), shared_memory=True))
    return gpus


_VULKAN_GPU = re.compile(r"^GPU\d+:\s*$", re.MULTILINE)
_VULKAN_HEAP = re.compile(r"^\s*memoryHeaps\[\d+\]:\s*$", re.MULTILINE)


def _probe_vulkan():
    output = _run_vulkaninfo()
    gpus, seen = [], set()
    for section in _VULKAN_GPU.split(output)[1:]:
        kind = _field(section, "deviceType")
        version = re.match(r"(\d+)\.(\d+)", _field(section, "apiVersion"))
        if not kind.endswith(("INTEGRATED_GPU", "DISCRETE_GPU")) or not version:
            continue  # Los dispositivos de tipo CPU son emuladores, más lentos que no usar gráfica.
        if tuple(map(int, version.groups())) < (1, 2):
            continue
        shared = kind.endswith("INTEGRATED_GPU")
        position = [_field(section, name) for name in ("pciDomain", "pciBus", "pciDevice")]
        pci = _pci(*map(_number, position)) if all(position) else ""
        if pci and pci in seen:
            continue  # La misma tarjeta, ofrecida por un segundo controlador.
        seen.add(pci)
        total, free = _vulkan_memory(section, shared)
        gpus.append(GPUInfo(
            name=_field(section, "deviceName") or "GPU", backends=("vulkan",), shared_memory=shared,
            vendor=_VENDORS.get(_number(_field(section, "vendorID")), "otro"), memory_total=total, memory_free=free,
            driver_version=_field(section, "driverInfo") or _field(section, "driverVersion").split(" ")[0], pci=pci))
    return gpus


def _field(text, name):
    match = re.search(rf"^\s*{name}\s*=\s*(.*?)\s*$", text, re.MULTILINE)
    return match[1] if match else ""


def _number(text):
    match = re.match(r"0x[0-9a-f]+|\d+", text, re.IGNORECASE)
    return int(match[0], 0) if match else 0


def _vulkan_memory(section, shared):
    """Memoria total y libre del mayor bloque utilizable."""
    heaps = []
    for text in _VULKAN_HEAP.split(section)[1:]:
        text = text.split("memoryTypes", 1)[0]
        # En una integrada, el bloque «propio» puede ser sólo la pequeña reserva de la BIOS.
        if shared or "DEVICE_LOCAL_BIT" in text:
            budget = _field(text, "budget")
            free = max(0, _number(budget) - _number(_field(text, "usage"))) if budget else None
            heaps.append((_number(_field(text, "size")), free))
    return max(heaps, key=lambda heap: heap[0], default=(None, None))


def _probes():
    if sys.platform == "darwin":
        # En los Mac con Intel sólo se admite CPU.
        return {"metal": _probe_metal} if _architecture() == "arm64" else {}
    if sys.platform == "win32":
        return {"cuda": _probe_cuda, "vulkan": _probe_vulkan}
    return {"cuda": _probe_cuda, "rocm": _probe_rocm, "vulkan": _probe_vulkan}


def _detect_gpus():
    """Ejecutar las sondas a la vez y juntar sus resultados."""
    results = {}

    def work(backend, probe):
        try:
            gpus = probe()
            results[backend] = ("ok" if gpus else "empty", gpus)
        except (_Missing, FileNotFoundError):
            results[backend] = ("missing", [])
        except subprocess.TimeoutExpired:
            results[backend] = ("timeout", [])
        except Exception:
            # Salida inesperada o error de la herramienta: se sigue sin ese acelerador.
            results[backend] = ("error", [])

    probes = _probes()
    threads = [Thread(target=work, args=item, name=f"hardware-{item[0]}", daemon=True) for item in probes.items()]
    for thread in threads:
        thread.start()
    # Un proceso atascado en el controlador puede no morir ni al cerrarlo: no se le espera más.
    deadline = time.monotonic() + PROBE_TIMEOUT * 1.5
    for thread in threads:
        thread.join(max(0, deadline - time.monotonic()))
    finished = {backend: results.get(backend, ("timeout", [])) for backend in probes}
    return _merge(finished), {backend: status for backend, (status, _) in finished.items()}


def _merge(results):
    """Una tarjeta que responde por CUDA o ROCm y por Vulkan es una sola."""
    gpus = [gpu for backend, (_, found) in results.items() if backend != "vulkan" for gpu in found]
    for candidate in results.get("vulkan", ("missing", []))[1]:
        for index, gpu in enumerate(gpus):
            if gpu.pci and candidate.pci:
                same = gpu.pci == candidate.pci
            else:
                same = (gpu.vendor, gpu.shared_memory) == (candidate.vendor, candidate.shared_memory)
            if same and "vulkan" not in gpu.backends:
                gpus[index] = gpu.model_copy(update={"backends": (*gpu.backends, "vulkan")})
                break
        else:
            gpus.append(candidate)
    return tuple(gpus)


# ----------------------------------------------------------------- Procesador

def _architecture():
    machine = platform.machine().lower()
    return {"amd64": "x86_64", "x64": "x86_64", "aarch64": "arm64"}.get(machine, machine)


@lru_cache(maxsize=1)
def _cpu():
    architecture = _architecture()
    try:
        name, flags = {"win32": _cpu_windows, "darwin": _cpu_macos}.get(sys.platform, _cpu_linux)()
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError, _Missing):
        name, flags = "", set()
    if architecture == "arm64":
        flags = {"NEON"}  # Forma parte de la arquitectura.
    logical = psutil.cpu_count() or 1
    return CPUInfo(
        name=name or platform.processor() or architecture, architecture=architecture,
        physical_cores=psutil.cpu_count(logical=False) or logical, logical_cores=logical,
        features=tuple(feature for feature in ("AVX", "AVX2", "AVX512", "NEON") if feature in flags))


def _cpu_windows():
    import winreg

    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
        name = str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()
    present = ctypes.WinDLL("kernel32").IsProcessorFeaturePresent
    # PF_AVX, PF_AVX2 y PF_AVX512F _INSTRUCTIONS_AVAILABLE.
    return name, {feature for feature, code in (("AVX", 39), ("AVX2", 40), ("AVX512", 41)) if present(code)}


def _cpu_linux():
    text = Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="replace")
    fields = dict(re.findall(r"^(model name|flags)\s*:\s*(.*)$", text, re.MULTILINE))
    flags = set(fields.get("flags", "").split())
    return fields.get("model name", ""), {
        feature for feature, flag in (("AVX", "avx"), ("AVX2", "avx2"), ("AVX512", "avx512f")) if flag in flags}


def _cpu_macos():
    command = _tool("sysctl", "/usr/sbin")
    name = run_tool(command, "-n", "machdep.cpu.brand_string").strip()
    if _architecture() == "arm64":
        return name, set()
    flags = set(run_tool(command, "-n", "machdep.cpu.features", "machdep.cpu.leaf7_features").upper().split())
    return name, {
        feature for feature, flag in (("AVX", "AVX1.0"), ("AVX2", "AVX2"), ("AVX512", "AVX512F")) if flag in flags}


# --------------------------------------------------------------------- Perfil

def _metal_budget(ram_total):
    """Parte de la RAM que macOS deja usar a la gráfica: dos tercios, o tres cuartos desde 36 GB."""
    return ram_total * 3 // 4 if ram_total >= 36 * 2**30 else ram_total * 2 // 3


def _with_ram(gpu, ram_total, ram_available):
    """Una gráfica con memoria compartida no puede usar más que la RAM disponible ahora."""
    if not gpu.shared_memory:
        return gpu
    total = gpu.memory_total or (_metal_budget(ram_total) if "metal" in gpu.backends else ram_total)
    free = min(value for value in (gpu.memory_free, total, ram_available) if value is not None)
    return gpu.model_copy(update={"memory_total": total, "memory_free": free})


class HardwareManager:
    """Perfil del equipo. RAM y disco se leen siempre; las gráficas se recuerdan unos segundos."""

    def __init__(self):
        self._lock = Lock()
        self._gpus, self._status, self._expires = (), {}, None

    def profile(self, refresh=False):
        """`refresh` vuelve a consultar las gráficas, por ejemplo antes de cargar un modelo."""
        with self._lock:
            hung = "timeout" in self._status.values()
            if self._expires is None or time.monotonic() >= self._expires or (refresh and not hung):
                self._gpus, self._status = _detect_gpus()
                hung = "timeout" in self._status.values()
                self._expires = time.monotonic() + (HUNG_TTL if hung else GPU_TTL)
            gpus, status = self._gpus, dict(self._status)
        memory = psutil.virtual_memory()
        version = platform.mac_ver()[0] if sys.platform == "darwin" else platform.release()
        return HardwareProfile(
            system={"win32": "Windows", "darwin": "macOS", "linux": "Linux"}.get(sys.platform, platform.system()),
            system_version=version, cpu=_cpu(), ram_total=memory.total, ram_available=memory.available,
            disk_free=self._disk_free(),
            gpus=tuple(_with_ram(gpu, memory.total, memory.available) for gpu in gpus), probes=status)

    @staticmethod
    def _disk_free():
        """Espacio libre donde se guardan los modelos."""
        folder = settings.LOCAL_PATHS.models
        while not folder.exists() and folder != folder.parent:
            folder = folder.parent
        try:
            return shutil.disk_usage(folder).free
        except OSError:
            return None


hardware = HardwareManager()
