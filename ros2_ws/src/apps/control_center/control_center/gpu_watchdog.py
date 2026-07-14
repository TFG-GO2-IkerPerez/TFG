from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any


Runner = Callable[..., subprocess.CompletedProcess[str]]

SCHEMA = "tfg.control_center.resources.v1"
GPU_QUERY = (
    "index,name,memory.total,memory.used,memory.free,temperature.gpu,utilization.gpu"
)
GPU_PROCESS_QUERY = "pid,process_name,used_memory"
MEMINFO_PATH = Path("/proc/meminfo")


def _read_meminfo(path: Path = MEMINFO_PATH) -> dict[str, Any]:
    values: dict[str, int] = {}
    try:
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            if ":" not in line:
                continue
            key, raw_value = line.split(":", 1)
            parts = raw_value.strip().split()
            if not parts:
                continue
            values[key] = int(parts[0])
    except (OSError, ValueError):
        return {"available": False, "error": "meminfo unavailable"}

    total_kib = values.get("MemTotal", 0)
    available_kib = values.get("MemAvailable", values.get("MemFree", 0))
    if total_kib <= 0:
        return {"available": False, "error": "meminfo invalid"}
    used_kib = max(total_kib - available_kib, 0)
    return {
        "available": True,
        "total_mib": round(total_kib / 1024),
        "available_mib": round(available_kib / 1024),
        "used_mib": round(used_kib / 1024),
        "used_percent": round((used_kib / total_kib) * 100.0, 1),
    }


def _to_int(value: str) -> int | None:
    cleaned = str(value or "").strip()
    if not cleaned or cleaned.upper() in {"N/A", "[N/A]"}:
        return None
    try:
        return int(float(cleaned))
    except ValueError:
        return None


def _parse_csv_lines(output: str) -> list[list[str]]:
    rows: list[list[str]] = []
    for line in output.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        rows.append([part.strip() for part in stripped.split(",")])
    return rows


def _gpu_from_nvidia_smi(
    runner: Runner,
    *,
    timeout_s: float,
) -> dict[str, Any]:
    command = [
        "nvidia-smi",
        f"--query-gpu={GPU_QUERY}",
        "--format=csv,noheader,nounits",
    ]
    try:
        result = runner(
            command,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
    except FileNotFoundError:
        error = "nvidia_smi_not_found"
    except subprocess.TimeoutExpired:
        error = "nvidia_smi_timeout"
    except OSError:
        error = "nvidia_smi_unavailable"
    else:
        error = None
    if error is not None:
        return {
            "available": False,
            "source": "nvidia-smi",
            "devices": [],
            "processes": [],
            "error": error,
        }
    if result.returncode != 0:
        return {
            "available": False,
            "source": "nvidia-smi",
            "devices": [],
            "processes": [],
            "error": "nvidia_smi_failed",
        }

    devices = []
    for row in _parse_csv_lines(result.stdout):
        if len(row) < 7:
            continue
        total = _to_int(row[2])
        used = _to_int(row[3])
        free = _to_int(row[4])
        used_percent = (
            round((used / total) * 100.0, 1)
            if total and used is not None and total > 0
            else None
        )
        devices.append(
            {
                "index": _to_int(row[0]),
                "name": row[1],
                "memory_total_mib": total,
                "memory_used_mib": used,
                "memory_free_mib": free,
                "memory_used_percent": used_percent,
                "temperature_c": _to_int(row[5]),
                "utilization_percent": _to_int(row[6]),
            }
        )

    processes: list[dict[str, Any]] = []
    process_command = [
        "nvidia-smi",
        f"--query-compute-apps={GPU_PROCESS_QUERY}",
        "--format=csv,noheader,nounits",
    ]
    try:
        process_result = runner(
            process_command,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        process_result = None
    if process_result is not None and process_result.returncode == 0:
        for row in _parse_csv_lines(process_result.stdout):
            if len(row) < 3:
                continue
            processes.append(
                {
                    "pid": _to_int(row[0]),
                    "memory_used_mib": _to_int(row[2]),
                }
            )

    return {
        "available": bool(devices),
        "source": "nvidia-smi",
        "devices": devices,
        "processes": processes,
    }


def _gpu_from_nvml() -> dict[str, Any] | None:
    try:
        import pynvml  # type: ignore[import-not-found]
    except Exception:
        return None

    try:
        pynvml.nvmlInit()
        devices = []
        processes: list[dict[str, Any]] = []
        for index in range(pynvml.nvmlDeviceGetCount()):
            handle = pynvml.nvmlDeviceGetHandleByIndex(index)
            memory = pynvml.nvmlDeviceGetMemoryInfo(handle)
            used_mib = round(memory.used / 1024 / 1024)
            total_mib = round(memory.total / 1024 / 1024)
            name = pynvml.nvmlDeviceGetName(handle)
            if isinstance(name, bytes):
                name = name.decode("utf-8", errors="replace")
            utilization = pynvml.nvmlDeviceGetUtilizationRates(handle)
            devices.append(
                {
                    "index": index,
                    "name": str(name),
                    "memory_total_mib": total_mib,
                    "memory_used_mib": used_mib,
                    "memory_free_mib": round(memory.free / 1024 / 1024),
                    "memory_used_percent": (
                        round((used_mib / total_mib) * 100.0, 1)
                        if total_mib > 0
                        else None
                    ),
                    "temperature_c": pynvml.nvmlDeviceGetTemperature(
                        handle, pynvml.NVML_TEMPERATURE_GPU
                    ),
                    "utilization_percent": utilization.gpu,
                }
            )
            try:
                running = pynvml.nvmlDeviceGetComputeRunningProcesses(handle)
            except pynvml.NVMLError:
                running = []
            for proc in running:
                processes.append(
                    {
                        "pid": int(proc.pid),
                        "name": "compute",
                        "memory_used_mib": round(proc.usedGpuMemory / 1024 / 1024),
                    }
                )
        return {
            "available": bool(devices),
            "source": "nvml",
            "devices": devices,
            "processes": processes,
        }
    except Exception:
        return {
            "available": False,
            "source": "nvml",
            "devices": [],
            "processes": [],
            "error": "nvml_unavailable",
        }
    finally:
        try:
            pynvml.nvmlShutdown()
        except Exception:
            pass


def collect_resource_snapshot(
    *,
    runner: Runner = subprocess.run,
    timeout_s: float = 0.8,
) -> dict[str, Any]:
    gpu = _gpu_from_nvml()
    if gpu is None or not gpu.get("available"):
        smi_gpu = _gpu_from_nvidia_smi(runner, timeout_s=timeout_s)
        if gpu is None or smi_gpu.get("available"):
            gpu = smi_gpu

    warnings: list[str] = []
    for device in gpu.get("devices", []):
        used_percent = device.get("memory_used_percent")
        temperature = device.get("temperature_c")
        if isinstance(used_percent, (int, float)) and used_percent >= 90:
            warnings.append("gpu_vram_high")
        if isinstance(temperature, int) and temperature >= 85:
            warnings.append("gpu_temperature_high")

    return {
        "schema": SCHEMA,
        "ram": _read_meminfo(),
        "gpu": {**gpu, "warnings": sorted(set(warnings))},
        "policy": {
            "gpu_reset_allowed": False,
            "shutdown_action": "terminate_owned_processes_only",
            "cloud_required": False,
        },
    }
