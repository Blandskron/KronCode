import json
import subprocess
import sys
import time
from collections import namedtuple
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

import psutil
from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TestCase
from django.urls import reverse

from apps.core import hardware
from apps.core.hardware import GPUInfo, HardwareManager


GIB = 2**30
Memory = namedtuple("Memory", "total available")


def vulkan_gpu(index, name, kind, vendor, heaps, api="1.3.280", pci=None):
    """Sección de `vulkaninfo`. El formato procede de una salida real (1.4.313, Iris Xe, Windows)."""
    text = f"""GPU{index}:
VkPhysicalDeviceProperties:
---------------------------
	apiVersion        = {api} (4211011)
	driverVersion     = 101.7088 (1661872)
	vendorID          = {vendor}
	deviceID          = 0x9a49
	deviceType        = PHYSICAL_DEVICE_TYPE_{kind}
	deviceName        = {name}

"""
    if pci is not None:
        text += f"""VkPhysicalDevicePCIBusInfoPropertiesEXT:
----------------------------------------
	pciDomain   = 0
	pciBus      = {pci}
	pciDevice   = 0
	pciFunction = 0

"""
    text += f"VkPhysicalDeviceMemoryProperties:\n=================================\nmemoryHeaps: count = {len(heaps)}\n"
    for number, (size, budget, usage, local) in enumerate(heaps):
        text += f"\tmemoryHeaps[{number}]:\n\t\tsize   = {size} ({size:#x}) ({size / GIB:.2f} GiB)\n"
        if budget is not None:
            text += f"\t\tbudget = {budget} ({budget:#x}) (1.00 GiB)\n\t\tusage  = {usage} ({usage:#x}) (0.00 B)\n"
        text += "\t\tflags: count = 1\n\t\t\tMEMORY_HEAP_DEVICE_LOCAL_BIT\n" if local else "\t\tflags:\n\t\t\tNone\n"
    return text + "memoryTypes: count = 1\n\tmemoryTypes[0]:\n\t\tpropertyFlags = 0x0001: count = 1\n" \
                  "\t\t\tMEMORY_PROPERTY_DEVICE_LOCAL_BIT\n\n"


def vulkan(*sections):
    return ("==========\nVULKANINFO\n==========\n\nGPU id : 0 (x) [VK_KHR_win32_surface]:\n\n"
            "Device Properties and Extensions:\n=================================\n" + "".join(sections))


IRIS = vulkan_gpu(0, "Intel(R) Iris(R) Xe Graphics", "INTEGRATED_GPU", "0x8086",
                  [(17012232192, 16206925824, 0, True)], api="1.4.323")
LLVMPIPE = vulkan_gpu(1, "llvmpipe (LLVM 17.0.6, 256 bits)", "CPU", "0x10005", [(16 * GIB, None, 0, True)])


class HardwareTests(SimpleTestCase):
    def profile(self, platform, outputs, *, machine="AMD64", ram=(32 * GIB, 20 * GIB), kfd=False):
        """Perfil con las herramientas indicadas. Una excepción como salida se lanza."""
        self.commands = []

        def tool(name, *_folders):
            name = name.removesuffix(".exe")
            if name != "cmd" and name not in outputs:
                raise hardware._Missing(name)
            return f"/tools/{name}"

        def run(command, *arguments, cwd=None):
            name = Path(command).name
            self.commands.append((name, *arguments))
            output = outputs["vulkaninfo" if name == "cmd" else name]
            if callable(output):
                output = output(*arguments)
            if isinstance(output, Exception):
                raise output
            return output

        exists = Path.exists
        with ExitStack() as stack:
            for item in (
                patch.object(hardware.sys, "platform", platform),
                patch.object(hardware.platform, "machine", return_value=machine),
                patch.object(hardware, "_tool", tool), patch.object(hardware, "run_tool", run),
                patch.object(hardware, "_cpu", return_value=hardware.CPUInfo(
                    name="CPU", architecture="x86_64", physical_cores=4, logical_cores=8, features=())),
                patch.object(hardware.psutil, "virtual_memory", return_value=Memory(*ram)),
                patch.object(Path, "exists", lambda path: kfd if path == Path("/dev/kfd") else exists(path)),
            ):
                stack.enter_context(item)
            return HardwareManager().profile()

    def test_windows_cuda_and_vulkan_describe_one_card(self):
        profile = self.profile("win32", {
            "nvidia-smi": "NVIDIA GeForce RTX 4070, 12282, 10961, 560.94, 00000000:01:00.0\n",
            "vulkaninfo": vulkan(
                vulkan_gpu(0, "NVIDIA GeForce RTX 4070", "DISCRETE_GPU", "0x10de",
                           [(12 * GIB, 11 * GIB, 0, True), (16 * GIB, None, 0, False)], pci=1),
                vulkan_gpu(1, "Intel(R) UHD Graphics 770", "INTEGRATED_GPU", "0x8086",
                           [(16 * GIB, 15 * GIB, 0, True)], pci=0)),
        })
        card, integrated = profile.gpus
        self.assertEqual((card.name, card.backends, card.driver_version),
                         ("NVIDIA GeForce RTX 4070", ("cuda", "vulkan"), "560.94"))
        self.assertEqual((card.memory_total, card.memory_free), (12282 * 2**20, 10961 * 2**20))
        self.assertFalse(card.shared_memory)
        self.assertEqual((integrated.vendor, integrated.backends, integrated.shared_memory),
                         ("intel", ("vulkan",), True))
        self.assertEqual(profile.accelerators, ("cuda", "vulkan"))

    def test_two_equal_cards_stay_two(self):
        line = "NVIDIA GeForce RTX 3090, 24576, 24000, 560.94, 00000000:{}:00.0\n"
        cards = [vulkan_gpu(index, "NVIDIA GeForce RTX 3090", "DISCRETE_GPU", "0x10de",
                            [(24 * GIB, None, 0, True)], pci=pci) for index, pci in enumerate((10, 1))]
        profile = self.profile("win32", {
            "nvidia-smi": line.format("01") + line.format("0A"), "vulkaninfo": vulkan(*cards)})
        self.assertEqual([(gpu.pci, gpu.backends) for gpu in profile.gpus],
                         [("0000:01:00", ("cuda", "vulkan")), ("0000:0a:00", ("cuda", "vulkan"))])

    def test_unified_nvidia_memory_uses_the_ram(self):
        profile = self.profile("linux", {
            "nvidia-smi": "NVIDIA GH200, [N/A], [N/A], 550.54, 00000009:01:00.0\n"}, machine="aarch64")
        self.assertEqual((profile.gpus[0].shared_memory, profile.gpus[0].memory_free), (True, 20 * GIB))

    def test_windows_vulkan_integrated_memory_is_limited_by_the_ram(self):
        profile = self.profile("win32", {"vulkaninfo": vulkan(IRIS)}, ram=(34024464384, 5 * GIB))
        gpu = profile.gpus[0]
        self.assertEqual((gpu.name, gpu.memory_total, gpu.memory_free),
                         ("Intel(R) Iris(R) Xe Graphics", 17012232192, 5 * GIB))
        self.assertEqual(profile.probes, {"cuda": "missing", "vulkan": "ok"})
        # Sin `cmd`, `vulkaninfo` espera sin fin cuando la aplicación no tiene consola.
        self.assertEqual(self.commands, [("cmd", "/d", "/c", "vulkaninfo.exe")])

    def test_vulkan_ignores_emulated_old_and_repeated_devices(self):
        heaps = [(256 * 2**20, None, 0, True), (8 * GIB, 7 * GIB, GIB, True), (32 * GIB, None, 0, False)]
        profile = self.profile("linux", {"vulkaninfo": vulkan(
            LLVMPIPE, vulkan_gpu(0, "AMD Radeon RX 6600 (RADV NAVI23)", "DISCRETE_GPU", "0x1002", heaps, pci=3),
            vulkan_gpu(2, "AMD Radeon RX 6600", "DISCRETE_GPU", "0x1002", heaps, pci=3),
            vulkan_gpu(3, "Antigua", "DISCRETE_GPU", "0x10de", heaps, api="1.1.0", pci=4))})
        self.assertEqual(len(profile.gpus), 1)
        self.assertEqual((profile.gpus[0].memory_total, profile.gpus[0].memory_free), (8 * GIB, 6 * GIB))
        only_emulated = self.profile("linux", {"vulkaninfo": vulkan(LLVMPIPE)})
        self.assertEqual((only_emulated.accelerators, only_emulated.probes["vulkan"]), ((), "empty"))

    def test_linux_rocm(self):
        output = json.dumps({
            "card0": {"Card Series": "Radeon RX 7900 XTX", "PCI Bus": "0000:03:00.0",
                      "VRAM Total Memory (B)": "25753026560", "VRAM Total Used Memory (B)": "1073741824"},
            "system": {"Driver version": "6.7.8"}})
        profile = self.profile("linux", {"rocm-smi": output}, kfd=True)
        gpu = profile.gpus[0]
        self.assertEqual((gpu.name, gpu.backends, gpu.memory_total, gpu.memory_free, gpu.driver_version),
                         ("Radeon RX 7900 XTX", ("rocm",), 25753026560, 25753026560 - GIB, "6.7.8"))
        # Las herramientas pueden estar instaladas sin que el controlador admita cálculo.
        self.assertEqual(self.profile("linux", {"rocm-smi": output}).probes["rocm"], "missing")

    def test_linux_amd_smi_when_rocm_smi_is_not_installed(self):
        def amd_smi(command, *_options):
            if command == "static":
                return json.dumps([{"gpu": 0, "asic": {"market_name": "Instinct MI300X"},
                                    "bus": {"bdf": "0000:0c:00.0"}, "driver": {"version": "6.10"}}])
            return json.dumps({"gpu_data": [{"gpu": 0, "mem_usage": {
                "total_vram": {"value": 196592, "unit": "MB"}, "free_vram": {"value": 190000, "unit": "MB"}}}]})

        gpu = self.profile("linux", {"amd-smi": amd_smi}, kfd=True).gpus[0]
        self.assertEqual((gpu.name, gpu.memory_total, gpu.memory_free, gpu.pci),
                         ("Instinct MI300X", 196592 * 2**20, 190000 * 2**20, "0000:0c:00"))

    def test_apple_silicon_shares_the_ram(self):
        output = json.dumps({"SPDisplaysDataType": [{
            "sppci_model": "Apple M2 Pro", "spdisplays_mtlgpufamilysupport": "spdisplays_metal3"}]})
        for ram, expected in (((16 * GIB, 12 * GIB), 16 * GIB * 2 // 3), ((64 * GIB, 60 * GIB), 48 * GIB)):
            profile = self.profile("darwin", {"system_profiler": output}, machine="arm64", ram=ram)
            self.assertEqual(profile.accelerators, ("metal",))
            self.assertEqual((profile.gpus[0].memory_total, profile.gpus[0].memory_free), (expected, expected))
        intel = self.profile("darwin", {"system_profiler": output}, machine="x86_64")
        self.assertEqual((intel.gpus, intel.probes), ((), {}))

    def test_cpu_only(self):
        for platform, probes in (("win32", {"cuda", "vulkan"}), ("linux", {"cuda", "rocm", "vulkan"})):
            profile = self.profile(platform, {})
            self.assertEqual((profile.gpus, profile.accelerators), ((), ()))
            self.assertEqual(profile.probes, dict.fromkeys(probes, "missing"))

    def test_failing_tool_does_not_hide_the_others(self):
        for failure, status in (
            (subprocess.TimeoutExpired("nvidia-smi", 2), "timeout"),
            (subprocess.CalledProcessError(9, "nvidia-smi"), "error"),
            (PermissionError(), "error"), ("NVIDIA-SMI has failed", "empty"),
        ):
            with self.subTest(failure):
                profile = self.profile("win32", {"nvidia-smi": failure, "vulkaninfo": vulkan(IRIS)})
                self.assertEqual(profile.probes["cuda"], status)
                self.assertEqual(profile.accelerators, ("vulkan",))
        for output in ("", "{}", "[]", '{"card0": {}}', '{"card0": []}'):
            with self.subTest(output):
                self.assertEqual(self.profile("linux", {"rocm-smi": output}, kfd=True).accelerators, ())


class ProcessTests(SimpleTestCase):
    """Procesos reales: límite de tiempo, errores y memoria de la consulta."""

    def test_hung_tool_and_its_children_are_stopped(self):
        with TemporaryDirectory() as folder:
            marker = Path(folder) / "pid"
            child = "import time; time.sleep(60)"
            code = (f"import subprocess, sys, time; from pathlib import Path; "
                    f"p = subprocess.Popen([sys.executable, '-c', {child!r}]); "
                    f"Path(sys.argv[1]).write_text(str(p.pid)); time.sleep(60)")
            started = time.monotonic()
            with self.assertRaises(subprocess.TimeoutExpired):
                hardware.run_tool(sys.executable, "-c", code, str(marker))
            self.assertLess(time.monotonic() - started, 10)
            pid = int(marker.read_text())
            deadline = time.monotonic() + 5
            while self.is_running(pid) and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertFalse(self.is_running(pid))

    @staticmethod
    def is_running(pid):
        try:
            return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
        except psutil.NoSuchProcess:
            return False

    def test_failed_tool_raises(self):
        with self.assertRaises(subprocess.CalledProcessError):
            hardware.run_tool(sys.executable, "-c", "raise SystemExit(9)")

    def test_stuck_probe_does_not_block_the_profile_and_is_not_repeated(self):
        release, calls = Event(), []
        self.addCleanup(release.set)

        def stuck():
            calls.append(1)
            release.wait(30)
            return []

        manager = HardwareManager()
        with patch.object(hardware, "_probes", lambda: {"vulkan": stuck}), patch.object(hardware, "PROBE_TIMEOUT", 0.2):
            started = time.monotonic()
            self.assertEqual(manager.profile().probes, {"vulkan": "timeout"})
            self.assertLess(time.monotonic() - started, 5)
            manager.profile(refresh=True)
        self.assertEqual(len(calls), 1)

    def test_gpus_are_remembered_and_ram_is_always_current(self):
        calls = []

        def probe():
            calls.append(1)
            return [GPUInfo(name="x", vendor="intel", backends=("vulkan",), shared_memory=True)]

        manager = HardwareManager()
        with patch.object(hardware, "_probes", lambda: {"vulkan": probe}), \
                patch.object(hardware.psutil, "virtual_memory") as memory:
            memory.return_value = Memory(16 * GIB, 8 * GIB)
            self.assertEqual(manager.profile().gpus[0].memory_free, 8 * GIB)
            memory.return_value = Memory(16 * GIB, 2 * GIB)
            self.assertEqual(manager.profile().gpus[0].memory_free, 2 * GIB)
            self.assertEqual(len(calls), 1)
            manager.profile(refresh=True)
            self.assertEqual(len(calls), 2)

    def test_tools_are_not_searched_in_the_working_folder(self):
        with TemporaryDirectory() as folder, patch.dict(hardware.os.environ, {"PATH": "."}):
            Path(folder, "nvidia-smi.exe").write_bytes(b"MZ")
            previous = Path.cwd()
            hardware.os.chdir(folder)
            try:
                with self.assertRaises(hardware._Missing):
                    hardware._tool("nvidia-smi")
            finally:
                hardware.os.chdir(previous)


class ThisComputerTests(TestCase):
    """Consulta real del equipo que ejecuta las pruebas, con o sin gráfica."""

    def test_profile_matches_the_system(self):
        profile = HardwareManager().profile()
        self.assertEqual(profile.ram_total, psutil.virtual_memory().total)
        self.assertTrue(0 < profile.ram_available <= profile.ram_total)
        self.assertEqual(profile.cpu.logical_cores, psutil.cpu_count())
        self.assertTrue(1 <= profile.cpu.physical_cores <= profile.cpu.logical_cores)
        self.assertTrue(profile.cpu.name)
        self.assertGreater(profile.disk_free, 0)
        self.assertEqual(set(profile.probes), set(hardware._probes()))
        for backend in profile.accelerators:
            self.assertEqual(profile.probes[backend], "ok")

    def test_view_requires_a_session_and_omits_identifiers(self):
        client = Client(headers={"host": "localhost"})
        url = reverse("hardware_profile")
        denied = client.get(url)
        self.assertEqual((denied.status_code, set(denied.json())), (401, {"detail"}))
        client.force_login(get_user_model().objects.create_user(username="viewer"))
        gpu = GPUInfo(name="x", vendor="nvidia", backends=("cuda",), memory_total=8, memory_free=4, pci="0000:01:00")
        with patch.object(hardware, "_detect_gpus", return_value=((gpu,), {"cuda": "ok"})), \
                patch.object(hardware.hardware, "_expires", None):
            response = client.get(url)
        self.addCleanup(setattr, hardware.hardware, "_expires", None)
        data = response.json()
        self.assertEqual((data["accelerators"], data["probes"]), (["cuda"], {"cuda": "ok"}))
        self.assertNotIn("pci", data["gpus"][0])
        self.assertIn("no-store", response.headers["Cache-Control"])
