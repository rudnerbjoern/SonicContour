# SPDX-License-Identifier: GPL-3.0-only
"""Best-effort hardware labels. Never retain raw command output or machine identifiers."""

import os
import platform
import re
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import soniccontour as sc
from soniccontour._batch_resources import available_bytes
from soniccontour._device import cuda_memory

from .report import Hardware

MIB = 1024**2


def package(name: str) -> str | None:
    try:
        return version(name)
    except PackageNotFoundError:
        return None


def command(*args: str) -> str:
    try:
        return subprocess.run(
            args, capture_output=True, timeout=8, text=True, errors="replace", check=True
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def label(value: str) -> str:
    return re.sub(r"[^\w .()+,@:®™-]", " ", value).strip()[:160]


def number(value: str) -> int | None:
    if value.isascii() and value.isdigit() and len(value) <= 16:
        return int(value) or None
    return None


def host() -> tuple[str, int | None, str]:
    """Return CPU model, physical MiB and a display adapter when available."""
    if sys.platform == "win32":
        info = command(
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "$ErrorActionPreference='Stop'; "
            "(Get-CimInstance Win32_Processor | Select-Object -First 1).Name; "
            "(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory; "
            "(Get-CimInstance Win32_VideoController | Select-Object -First 1).Name",
        ).splitlines()
        if len(info) >= 2:
            return info[0], (number(info[1]) or 0) // MIB or None, info[2] if len(info) > 2 else ""
    if sys.platform == "darwin":
        cpu = command("sysctl", "-n", "machdep.cpu.brand_string")
        ram = number(command("sysctl", "-n", "hw.memsize"))
        display = command("system_profiler", "SPDisplaysDataType")
        match = re.search(r"Chipset Model:\s*([^\n]+)", display)
        return cpu, (ram or 0) // MIB or None, match[1] if match else ""
    if sys.platform == "linux":
        try:
            info = Path("/proc/cpuinfo").read_text(errors="replace")
            cpu = re.search(r"^(?:model name|Hardware)\s*:\s*(.+)", info, re.M)
            ram_kib = Path("/proc/meminfo").read_text().splitlines()[0].split()[1]
            gpu = re.search(r"(?:VGA compatible|3D|Display) controller: (.+)", command("lspci"))
            return (
                cpu[1] if cpu else "",
                (number(ram_kib) or 0) // 1024 or None,
                gpu[1] if gpu else "",
            )
        except (OSError, IndexError):
            pass
    return "", None, ""


def detect() -> tuple[Hardware, int | None]:
    """Warm CUDA once and return the hardware and fixed pool budget in MiB."""
    cpu, total, display = host()
    profile = Hardware(
        os=label(platform.system() + " " + platform.release()) or "Unknown",
        architecture=label(platform.machine()) or "Unknown",
        cpu=label(cpu) or label(platform.processor()) or "Unknown",
        logical_cpus=os.cpu_count(),
        ram_mib=total,
        available_mib=available_bytes() // MIB or None,
        gpu=label(display) or None,
        vram_mib=None,
        driver=None,
        compute=None,
        cuda="not-installed" if package("cupy-cuda13x") is None else "unavailable",
    )
    lines = command(
        "nvidia-smi",
        "--query-gpu=name,memory.total,driver_version",
        "--format=csv,noheader,nounits",
    ).splitlines()
    if lines and len(fields := lines[0].rsplit(", ", 2)) == 3:
        profile.gpu = label(fields[0]) or profile.gpu
        profile.vram_mib = number(fields[1])
        profile.driver = label(fields[2]) or None
    if profile.cuda == "not-installed":
        return profile, None
    try:
        if sc.warmup("cuda", idle_timeout_s=None):
            import cupy as cp  # pyright: ignore[reportMissingModuleSource]

            total_bytes, pool_bytes = cuda_memory()
            props = cp.cuda.runtime.getDeviceProperties(0)
            name = props.get("name")
            if isinstance(name, bytes):
                profile.gpu = label(name.decode(errors="replace")) or "CUDA GPU"
            profile.vram_mib = total_bytes // MIB
            major, minor = props.get("major"), props.get("minor")
            if isinstance(major, int) and isinstance(minor, int):
                profile.compute = f"{major}.{minor}"
            profile.cuda = "ready"
            return profile, pool_bytes // MIB
    except (ImportError, OSError, RuntimeError, ValueError, MemoryError):
        pass
    return profile, None
