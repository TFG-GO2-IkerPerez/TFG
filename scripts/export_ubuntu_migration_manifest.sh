#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
output=""
include_status="true"

usage() {
  cat <<EOF
Uso:
  ./scripts/export_ubuntu_migration_manifest.sh [--output RUTA] [--no-status]

Genera un manifiesto JSON local para preparar la migracion del TFG a otro
portatil Ubuntu. No instala nada, no publica en ROS y no lee secretos; solo
registra versiones, rama Git, estado de worktree y comandos de validacion.

Opciones:
  --output RUTA   Ruta de salida. Por defecto var/migration/<timestamp>.json
  --no-status     No incluir lista de ficheros modificados/untracked.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --output)
      [[ $# -ge 2 ]] || { echo "Falta valor para --output" >&2; exit 2; }
      output="$2"
      shift 2
      ;;
    --no-status)
      include_status="false"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Opcion no soportada: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [[ -z "$output" ]]; then
  mkdir -p "$repo_root/var/migration"
  output="$repo_root/var/migration/ubuntu_migration_manifest_$(date '+%Y%m%d-%H%M%S').json"
else
  mkdir -p "$(dirname "$output")"
fi

python3 - "$repo_root" "$output" "$include_status" <<'PY'
from __future__ import annotations

import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

repo_root = Path(sys.argv[1]).resolve()
output = Path(sys.argv[2]).resolve()
include_status = sys.argv[3].lower() == "true"


def run(cmd: list[str], *, cwd: Path | None = None, timeout: int = 8) -> dict[str, Any]:
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd or repo_root),
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "stdout": proc.stdout.strip(),
            "stderr": proc.stderr.strip(),
        }
    except FileNotFoundError:
        return {"ok": False, "returncode": 127, "stdout": "", "stderr": "not found"}
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout if isinstance(exc.stdout, str) else ""
        return {"ok": False, "returncode": 124, "stdout": stdout.strip(), "stderr": "timeout"}


def first_line(result: dict[str, Any]) -> str:
    value = str(result.get("stdout") or result.get("stderr") or "")
    return value.splitlines()[0] if value.splitlines() else ""


def command_version(command: str, args: list[str] | None = None) -> dict[str, Any]:
    path = shutil.which(command)
    data: dict[str, Any] = {"path": path, "available": path is not None}
    if path:
        result = run([command, *(args or ["--version"])], timeout=8)
        data.update({"ok": result["ok"], "version": first_line(result)})
    return data


def read_os_release() -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        for line in Path("/etc/os-release").read_text(encoding="utf-8").splitlines():
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key] = value.strip().strip('"')
    except OSError:
        pass
    return values


def git_info() -> dict[str, Any]:
    status = run(["git", "status", "--porcelain=v1", "--branch"], timeout=10)
    status_lines = status["stdout"].splitlines() if status["stdout"] else []
    changed = [line for line in status_lines if not line.startswith("## ")]
    tracked_changed = [line for line in changed if not line.startswith("?? ")]
    untracked = [line for line in changed if line.startswith("?? ")]
    data: dict[str, Any] = {
        "branch": first_line(run(["git", "rev-parse", "--abbrev-ref", "HEAD"])),
        "head": first_line(run(["git", "rev-parse", "HEAD"])),
        "remote_origin": first_line(run(["git", "remote", "get-url", "origin"])),
        "upstream": first_line(run(["git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"])),
        "dirty": bool(changed),
        "changed_count": len(changed),
        "tracked_changed_count": len(tracked_changed),
        "untracked_count": len(untracked),
    }
    if include_status:
        data["status_short"] = changed[:500]
        data["status_truncated"] = len(changed) > 500
    return data


def dpkg_versions(packages: list[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for package in packages:
        query = run(["dpkg-query", "-W", "-f=${Version}", package], timeout=4)
        result[package] = query["stdout"] if query["ok"] and query["stdout"] else "not-installed"
    return result


def service_state(scope: str, name: str) -> dict[str, Any]:
    cmd = ["systemctl"]
    if scope == "user":
        cmd.append("--user")
    cmd.extend(["is-active", name])
    result = run(cmd, timeout=5)
    return {"active": result["ok"], "state": result["stdout"] or result["stderr"]}


def env_presence(names: list[str]) -> dict[str, bool]:
    return {name: bool(os.environ.get(name)) for name in names}


def existing_paths(paths: list[str]) -> dict[str, bool]:
    return {path: (repo_root / path).exists() for path in paths}


def df_mounts(paths: list[str]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for path in paths:
        query = run(["df", "-Pm", path], timeout=4)
        lines = query["stdout"].splitlines() if query["stdout"] else []
        if len(lines) >= 2:
            parts = lines[1].split()
            if len(parts) >= 6:
                result[path] = {
                    "filesystem": parts[0],
                    "total_mib": int(parts[1]) if parts[1].isdigit() else parts[1],
                    "used_mib": int(parts[2]) if parts[2].isdigit() else parts[2],
                    "available_mib": int(parts[3]) if parts[3].isdigit() else parts[3],
                    "use_percent": parts[4],
                    "mountpoint": parts[5],
                }
                continue
        result[path] = {"ok": False, "detail": query["stderr"] or query["stdout"]}
    return result


def docker_system_df_summary() -> list[dict[str, Any]]:
    if not shutil.which("docker"):
        return []
    query = run(["docker", "system", "df", "--format", "{{json .}}"], timeout=10)
    rows: list[dict[str, Any]] = []
    for line in query["stdout"].splitlines() if query["stdout"] else []:
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def nvidia_smi_query() -> dict[str, Any]:
    if not shutil.which("nvidia-smi"):
        return {"available": False}
    result = run(
        [
            "nvidia-smi",
            "--query-gpu=name,driver_version,memory.total",
            "--format=csv,noheader,nounits",
        ],
        timeout=6,
    )
    if not result["ok"] or not result["stdout"]:
        return {"available": True, "ok": False, "detail": result["stderr"] or result["stdout"]}
    rows = []
    for line in result["stdout"].splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) >= 3:
            rows.append({"name": parts[0], "driver_version": parts[1], "memory_total_mib": parts[2]})
    return {"available": True, "ok": True, "gpus": rows}

manifest: dict[str, Any] = {
    "schema": "tfg.ubuntu_migration_manifest.v1",
    "generated_at_epoch": int(time.time()),
    "generated_at_local": time.strftime("%Y-%m-%d %H:%M:%S %z"),
    "host": {
        "hostname": socket.gethostname(),
        "user": os.environ.get("USER") or os.environ.get("LOGNAME"),
        "kernel": platform.release(),
        "machine": platform.machine(),
        "platform": platform.platform(),
        "os_release": read_os_release(),
        "ips": first_line(run(["hostname", "-I"])),
    },
    "repo": git_info(),
    "disk": {
        "df_mib": df_mounts(["/", "/home", "/var"]),
        "docker_system_df": docker_system_df_summary(),
        "notes": [
            "Docker Build Cache grande suele vivir en /var/lib/containerd y no debe migrarse como estado canonico.",
            "Para el portatil RTX se recomienda dedicar 150 GiB a Ubuntu; gate minimo 140 GiB de raiz y 45 GiB libres tras bootstrap.",
        ],
    },
    "tools": {
        "git": command_version("git"),
        "python3": command_version("python3", ["--version"]),
        "docker": command_version("docker", ["--version"]),
        "docker_compose": command_version("docker", ["compose", "version"]),
        "gh": command_version("gh", ["--version"]),
        "ros2": command_version("ros2", ["--help"]),
        "rviz2": command_version("rviz2", ["--help"]),
        "gazebo": command_version("gazebo", ["--version"]),
        "gz": command_version("gz", ["--version"]),
        "piper": command_version("piper", ["--help"]),
    },
    "packages": dpkg_versions([
        "ros-humble-desktop",
        "ros-humble-rviz2",
        "ros-humble-navigation2",
        "ros-humble-nav2-bringup",
        "ros-humble-rmw-cyclonedds-cpp",
        "ros-humble-rosbag2",
        "gazebo",
        "gz-harmonic",
        "docker-ce",
        "nvidia-driver-470",
    ]),
    "graphics": {
        "display": os.environ.get("DISPLAY", ""),
        "wayland_display": os.environ.get("WAYLAND_DISPLAY", ""),
        "xdg_session_type": os.environ.get("XDG_SESSION_TYPE", ""),
        "glxinfo": first_line(run(["glxinfo", "-B"], timeout=5)),
        "nvidia_smi": nvidia_smi_query(),
    },
    "services": {
        "ssh": service_state("system", "ssh"),
        "docker": service_state("system", "docker"),
        "gnome_remote_desktop_user": service_state("user", "gnome-remote-desktop.service"),
    },
    "environment_presence": env_presence([
        "ROS_DOMAIN_ID",
        "RMW_IMPLEMENTATION",
        "CYCLONEDDS_URI",
        "TFG_YOLO26_WEIGHTS",
        "TFG_YOLO26_DEPLOYMENT_MANIFEST",
        "OPENAI_API_KEY",
        "GEMINI_API_KEY",
    ]),
    "repo_paths": existing_paths([
        ".venv",
        ".deps",
        "ros2_ws/src",
        "config/perception",
        "base fria",
        "scripts/tfg_ubuntu_workstation.sh",
        "scripts/tfg_control_center.sh",
        "scripts/validate_hri_offline_release.sh",
        "scripts/smoke_lab_discovery_hri.sh",
        "scripts/install_v2_visualizacion_desktop.sh",
    ]),
    "new_host_acceptance_commands": [
        "./scripts/doctor_bootstrap_ready.sh",
        "./scripts/doctor_ubuntu_robotics_tools.sh",
        "./scripts/doctor_ubuntu_accelerated_host.sh",
        "./scripts/accept_ubuntu_migration_target.sh --source-manifest /ruta/source_manifest.json --step-timeout 1200",
        "./scripts/export_ubuntu_migration_manifest.sh --no-status --output var/migration/target_manifest.json",
        "./scripts/compare_ubuntu_migration_manifests.sh --source /ruta/source_manifest.json --target var/migration/target_manifest.json --target-host",
        "./scripts/validate_hri_offline_release.sh",
        "./scripts/audit_perception_inventory_contract.sh --generate-lab-discovery --seed 42 --min-objects 8 --max-objects 8 --mode hardware",
        "./scripts/smoke_tfg_control_center.sh",
        "DISPLAY=:0 WAYLAND_DISPLAY=wayland-0 XDG_RUNTIME_DIR=/run/user/1000 ./scripts/smoke_tfg_control_center_graphical.sh",
        "./scripts/smoke_lab_discovery_hri.sh",
    ],
    "migration_policy": {
        "canonical_target_os": "Ubuntu 22.04 LTS native for ROS2 Humble",
        "windows_role": "client only: SSH, RDP, browser",
        "copy_policy": "migrate through Git plus cold scripts; do not copy build/install/log/var caches as source of truth",
        "dirty_repo_warning": "commit and push intended WIP before making the new laptop canonical",
    },
}

output.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
print(f"[PASS] Manifiesto de migracion generado: {output}")
print(f"dirty={manifest['repo']['dirty']} changed_count={manifest['repo']['changed_count']}")
PY
