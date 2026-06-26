#!/usr/bin/env bash
set -euo pipefail

source_manifest=""
target_manifest=""
mode="target"
expected_gpu_regex="${TFG_EXPECTED_GPU_REGEX:-RTX 4060|GeForce RTX 4060|NVIDIA RTX 4060}"
min_gpu_memory_mib="${TFG_MIN_GPU_MEMORY_MIB:-7000}"
allow_dirty_target="false"
allow_different_head="false"
allow_different_branch="false"
allow_different_remote="false"

usage() {
  cat <<EOF
Uso:
  ./scripts/compare_ubuntu_migration_manifests.sh --source SOURCE.json --target TARGET.json [opciones]

Opciones:
  --source FILE              Manifiesto generado en el host origen.
  --target FILE              Manifiesto generado en el host destino.
  --source-host              Comparacion laxa para rehearsal en el mismo host.
  --target-host              Comparacion estricta para portatil nuevo. Default.
  --allow-dirty-target       No falla si el target tiene worktree sucio; lo reporta WARN.
  --allow-different-head     No exige mismo commit.
  --allow-different-branch   No exige misma rama.
  --allow-different-remote   No exige mismo remote origin.
  --expected-gpu-regex REGEX Regex esperada para GPU target. Default: $expected_gpu_regex.
  --min-gpu-memory-mib N     VRAM minima target. Default: $min_gpu_memory_mib.
  -h, --help                 Muestra esta ayuda.

Contrato:
  - No instala dependencias.
  - No toca ROS ni robot.
  - Solo lee JSON de manifiestos.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --source)
      [[ $# -ge 2 ]] || { echo "Falta valor para --source" >&2; exit 2; }
      source_manifest="$2"
      shift 2
      ;;
    --target)
      [[ $# -ge 2 ]] || { echo "Falta valor para --target" >&2; exit 2; }
      target_manifest="$2"
      shift 2
      ;;
    --source-host)
      mode="source"
      shift
      ;;
    --target-host)
      mode="target"
      shift
      ;;
    --allow-dirty-target)
      allow_dirty_target="true"
      shift
      ;;
    --allow-different-head)
      allow_different_head="true"
      shift
      ;;
    --allow-different-branch)
      allow_different_branch="true"
      shift
      ;;
    --allow-different-remote)
      allow_different_remote="true"
      shift
      ;;
    --expected-gpu-regex)
      [[ $# -ge 2 ]] || { echo "Falta valor para --expected-gpu-regex" >&2; exit 2; }
      expected_gpu_regex="$2"
      shift 2
      ;;
    --min-gpu-memory-mib)
      [[ $# -ge 2 ]] || { echo "Falta valor para --min-gpu-memory-mib" >&2; exit 2; }
      min_gpu_memory_mib="$2"
      shift 2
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

[[ -n "$source_manifest" ]] || { echo "Falta --source" >&2; usage >&2; exit 2; }
[[ -n "$target_manifest" ]] || { echo "Falta --target" >&2; usage >&2; exit 2; }
[[ -f "$source_manifest" ]] || { echo "No existe source: $source_manifest" >&2; exit 1; }
[[ -f "$target_manifest" ]] || { echo "No existe target: $target_manifest" >&2; exit 1; }

python3 - <<'PY' "$source_manifest" "$target_manifest" "$mode" "$expected_gpu_regex" "$min_gpu_memory_mib" "$allow_dirty_target" "$allow_different_head" "$allow_different_branch" "$allow_different_remote"
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

source_path = Path(sys.argv[1])
target_path = Path(sys.argv[2])
mode = sys.argv[3]
expected_gpu_regex = sys.argv[4]
min_gpu_memory_mib = int(sys.argv[5])
allow_dirty_target = sys.argv[6].lower() == "true"
allow_different_head = sys.argv[7].lower() == "true"
allow_different_branch = sys.argv[8].lower() == "true"
allow_different_remote = sys.argv[9].lower() == "true"

source = json.loads(source_path.read_text(encoding="utf-8"))
target = json.loads(target_path.read_text(encoding="utf-8"))

fails: list[str] = []
warns: list[str] = []
passes: list[str] = []


def nested(data: dict[str, Any], path: str, default: Any = "") -> Any:
    current: Any = data
    for part in path.split("."):
        if not isinstance(current, dict):
            return default
        current = current.get(part, default)
    return current


def check_equal(label: str, path: str, *, allow: bool = False) -> None:
    left = nested(source, path)
    right = nested(target, path)
    if left == right:
        passes.append(f"{label}: {left}")
    elif allow:
        warns.append(f"{label}: source={left!r} target={right!r}")
    else:
        fails.append(f"{label}: source={left!r} target={right!r}")


if source.get("schema") != "tfg.ubuntu_migration_manifest.v1":
    fails.append(f"source schema no soportado: {source.get('schema')!r}")
else:
    passes.append("source schema OK")

if target.get("schema") != "tfg.ubuntu_migration_manifest.v1":
    fails.append(f"target schema no soportado: {target.get('schema')!r}")
else:
    passes.append("target schema OK")

check_equal("remote origin", "repo.remote_origin", allow=allow_different_remote)
check_equal("branch", "repo.branch", allow=allow_different_branch)
check_equal("head", "repo.head", allow=allow_different_head)

if nested(target, "repo.dirty", False):
    detail = f"target worktree sucio changed_count={nested(target, 'repo.changed_count', '?')}"
    if allow_dirty_target:
        warns.append(detail)
    else:
        fails.append(detail)
else:
    passes.append("target worktree limpio")

os_id = nested(target, "host.os_release.ID")
os_version = nested(target, "host.os_release.VERSION_ID")
if os_id == "ubuntu" and os_version == "22.04":
    passes.append("target Ubuntu 22.04 OK")
else:
    fails.append(f"target OS inesperado: ID={os_id!r} VERSION_ID={os_version!r}")

required_paths = [
    "ros2_ws/src",
    "base fria",
    "scripts/tfg_control_center.sh",
    "scripts/validate_hri_offline_release.sh",
    "scripts/smoke_lab_discovery_hri.sh",
]
target_repo_paths = target.get("repo_paths") if isinstance(target.get("repo_paths"), dict) else {}
for item in required_paths:
    if bool(target_repo_paths.get(item)):
        passes.append(f"target path OK: {item}")
    else:
        fails.append(f"target path missing: {item}")

if mode == "target":
    nvidia = nested(target, "graphics.nvidia_smi", {})
    if not isinstance(nvidia, dict) or not nvidia.get("available") or not nvidia.get("ok"):
        fails.append(f"target nvidia-smi no operativo: {nvidia!r}")
    else:
        gpus = nvidia.get("gpus") or []
        matched = False
        enough_memory = False
        for gpu in gpus:
            name = str(gpu.get("name", ""))
            try:
                memory = int(str(gpu.get("memory_total_mib", "0")).strip())
            except ValueError:
                memory = 0
            if re.search(expected_gpu_regex, name, flags=re.IGNORECASE):
                matched = True
            if memory >= min_gpu_memory_mib:
                enough_memory = True
        if matched:
            passes.append(f"target GPU match regex: {expected_gpu_regex}")
        else:
            fails.append(f"target GPU no coincide con regex {expected_gpu_regex!r}: {gpus!r}")
        if enough_memory:
            passes.append(f"target VRAM >= {min_gpu_memory_mib} MiB")
        else:
            fails.append(f"target VRAM insuficiente < {min_gpu_memory_mib} MiB: {gpus!r}")
else:
    passes.append("modo source-host: se omite exigencia RTX/nvidia-smi")

print("# Comparacion de manifiestos TFG")
print(f"source: {source_path}")
print(f"target: {target_path}")
print(f"mode: {mode}")
for item in passes:
    print(f"[PASS] {item}")
for item in warns:
    print(f"[WARN] {item}")
for item in fails:
    print(f"[FAIL] {item}")

if fails:
    sys.exit(1)
sys.exit(0)
PY
