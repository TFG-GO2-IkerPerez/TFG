#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="$repo_root/.venv/bin/python"
backend="dry_run"
armed="0"
preflight_only="0"
interface="${TFG_GO2_INTERFACE:-}"
domain="${TFG_GO2_SDK2_DOMAIN_ID:-0}"
gate_report="${TFG_GO2_GATE_REPORT_PATH:-}"
pid_file="${TFG_GO2_BRIDGE_PID_FILE:-$repo_root/var/go2_lab_safe/command_bridge.pid}"
adapter_pid_file="${TFG_GO2_ACTION_STATE_ADAPTER_PID_FILE:-$(dirname "$pid_file")/action_state_adapter.pid}"
lock_file="${TFG_GO2_BRIDGE_LOCK_FILE:-${pid_file}.lock}"
bridge_pid=""
adapter_pid=""
bridge_pid_tmp=""
adapter_pid_tmp=""
bridge_module="go2_bridge.command_bridge"
adapter_module="go2_bridge.action_state_adapter_node"

usage() {
  cat <<'EOF'
Uso:
  ./scripts/run_go2_command_bridge.sh
  ./scripts/run_go2_command_bridge.sh --sdk2 --armed --interface eno1 --gate-report RUTA
  ./scripts/run_go2_command_bridge.sh --preflight-only --sdk2 --armed \
    --interface eno1 --gate-report RUTA

Sin argumentos consume y audita envelopes en dry-run. El backend SDK2 abre el
canal fisico solo con armado explicito, perfil HARDWARE_*_LAB actuante e informe
presencial vigente. StopMove sigue siendo prioritario dentro del bridge.

Arrancar el proceso SDK2 no autoriza Move. Cada Move exige ademas una aprobacion
privada vigente en TFG_GO2_COMMAND_SET_APPROVAL_PATH y autoridad HMAC configurada
mediante TFG_GO2_AUTHORITY_KEY_FILE, TFG_GO2_AUTHORITY_KEY_ID,
TFG_GO2_AUTHORITY_KEY_VERSION y TFG_GO2_AUTHORITY_PRODUCER_ID. El launcher
rechaza TFG_GO2_AUTHORITY_KEY inline: solo admite material mediante archivo
privado. StopMove es la unica excepcion sin firma.

--preflight-only valida exclusivamente configuracion y evidencia local. No carga
ROS, no inicializa SDK2, no abre red y no publica comandos.
EOF
}

while (($#)); do
  case "$1" in
    --dry-run)
      backend="dry_run"
      shift
      ;;
    --sdk2)
      backend="sdk2"
      shift
      ;;
    --armed)
      armed="1"
      shift
      ;;
    --preflight-only)
      preflight_only="1"
      shift
      ;;
    --interface)
      interface="${2:?Falta interfaz tras --interface}"
      shift 2
      ;;
    --domain)
      domain="${2:?Falta dominio tras --domain}"
      shift 2
      ;;
    --gate-report)
      gate_report="${2:?Falta ruta tras --gate-report}"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      printf '[FAIL] Argumento desconocido: %s\n' "$1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [[ ! -x "$python_bin" ]]; then
  printf '[FAIL] Falta el Python validado del repo: %s\n' "$python_bin" >&2
  exit 2
fi

if [[ ! "$domain" =~ ^[0-9]{1,3}$ ]] || ((10#$domain > 232)); then
  printf '[FAIL] El dominio SDK2 debe ser un entero entre 0 y 232: %s\n' "$domain" >&2
  exit 2
fi
domain="$((10#$domain))"

if [[ -n "${TFG_GO2_AUTHORITY_KEY:-}" ]]; then
  if [[ "$backend" == "sdk2" ]]; then
    printf '[FAIL] SDK2 rechaza TFG_GO2_AUTHORITY_KEY inline; usa un archivo privado.\n' >&2
    exit 2
  fi
  unset TFG_GO2_AUTHORITY_KEY
fi

if [[ "$backend" == "sdk2" ]]; then
  bridge_module="go2_bridge.command_bridge_node"
  if [[ "$armed" != "1" ]]; then
    printf '[FAIL] SDK2 exige --armed en esta invocacion.\n' >&2
    exit 2
  fi
  target_mode="${TFG_TARGET_MODE:-HARDWARE_SAFE_LAB}"
  case "$target_mode" in
    HARDWARE_MICRO_LAB|HARDWARE_MAPPED_LAB|HARDWARE_FULL_LAB)
      ;;
    *)
      printf '[FAIL] SDK2 base exige un perfil actuante MICRO, MAPPED o FULL; actual=%s\n' "$target_mode" >&2
      exit 2
      ;;
  esac
  if [[ -z "$interface" || ! -d "/sys/class/net/$interface" ]]; then
    printf '[FAIL] Interfaz SDK2 inexistente o no declarada: %s\n' "${interface:-<vacia>}" >&2
    exit 2
  fi
  if [[ -z "$gate_report" || ! -f "$gate_report" ]]; then
    printf '[FAIL] SDK2 exige --gate-report con evidencia presencial existente.\n' >&2
    exit 2
  fi
else
  target_mode="${TFG_TARGET_MODE:-SIMULATION}"
fi

export PYTHONPATH="$repo_root/ros2_ws/src/bridges/go2_bridge:$repo_root/.deps/unitree/unitree_sdk2_python:${PYTHONPATH:-}"
export TFG_GO2_BRIDGE_BACKEND="$backend"
export TFG_GO2_BRIDGE_ARMED="$armed"
export TFG_GO2_SDK2_DOMAIN_ID="$domain"
export TFG_GO2_SDK2_INTERFACE="$interface"
export TFG_GO2_GATE_REPORT_PATH="$gate_report"
export TFG_TARGET_MODE="$target_mode"

run_sdk2_static_preflight() {
  "$python_bin" - "$repo_root" "$gate_report" "$target_mode" <<'PY'
from __future__ import annotations

import ast
import inspect
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

repo_root = Path(sys.argv[1]).resolve()
expected_venv = (repo_root / ".venv").resolve()
active_venv = Path(sys.prefix).resolve()
if active_venv != expected_venv or sys.prefix == sys.base_prefix:
    raise SystemExit(
        f"[FAIL] Python fuera de la .venv del repo: prefix={active_venv} "
        f"expected={expected_venv}"
    )

from go2_bridge import command_bridge_node
from go2_bridge.authority import (
    LiveSafetyAuthoritySigner,
    LiveSafetyAuthorityVerifier,
    TelemetryAuthoritySigner,
    TelemetryAuthorityVerifier,
    load_authority_key_from_env,
    load_authority_keyring_from_env,
    load_authority_producer_id,
    validate_command_set_approval,
)
from go2_bridge.command_bridge import (
    ACTUATING_TARGET_PROFILES,
    BridgeRuntimeConfig,
    DEFAULT_ACTION_ALLOWLIST_PATH,
    validate_gate_report,
)
from go2_bridge.command_bridge_node import build_identity_gate
from go2_bridge.physical_completion import load_physical_completion_policy
from go2_bridge.robot_identity import ObservedRobotIdentityLatch
from go2_bridge.sdk2_publisher import SDK2_API_IDS

gate_report = Path(sys.argv[2]).expanduser().resolve()
target_mode = sys.argv[3]
results: list[tuple[str, bool, str]] = []
state: dict[str, object] = {}


def checked(name: str, callback: Callable[[], str]) -> None:
    try:
        detail = callback()
    except Exception as exc:
        results.append((name, False, str(exc)))
    else:
        results.append((name, True, str(detail or "ok")))


def check_gate_report() -> str:
    state["gate_report"] = validate_gate_report(
        gate_report,
        target_mode=target_mode,
    )
    return f"schema v2, perfil {target_mode} y sello canonico validos"


def check_evidence_integrity() -> str:
    completed = subprocess.run(
        [
            str(repo_root / "scripts" / "go2_lab_gate_evidence.sh"),
            "validate",
            "--report",
            str(gate_report),
        ],
        cwd=repo_root,
        env=os.environ.copy(),
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip().splitlines()
        raise RuntimeError(detail[-1] if detail else "validador de evidencia fallo")
    return "sello y contenido SHA-256 de cada evidencia coinciden"


def check_authority() -> str:
    active_key = load_authority_key_from_env(required=True)
    assert active_key is not None
    active_key.require_active()
    keys = load_authority_keyring_from_env(required=True)
    producer_id = load_authority_producer_id(required=True)
    assert producer_id is not None
    identities = {(key.key_id, key.key_version) for key in keys}
    if (active_key.key_id, active_key.key_version) not in identities:
        raise RuntimeError("la clave firmante no forma parte del keyring aceptado")
    state.update(active_key=active_key, authority_keys=keys, producer_id=producer_id)
    return f"clave firmante activa y {len(keys)} identidad(es) verificadora(s)"


def check_telemetry_attestation() -> str:
    active_key = state.get("active_key")
    keys = state.get("authority_keys")
    producer_id = state.get("producer_id")
    if active_key is None or keys is None or not isinstance(producer_id, str):
        raise RuntimeError("depende de authority_keys valida")

    generated_at_ns = time.time_ns()
    telemetry = {
        "schema": "tfg.go2.telemetry-status.v1",
        "generated_at_ns": generated_at_ns,
    }
    signed_telemetry = TelemetryAuthoritySigner(active_key).sign(
        telemetry,
        sequence=1,
    )
    TelemetryAuthorityVerifier(keys).verify(signed_telemetry)

    updated_at = datetime.now(timezone.utc).isoformat()
    live_safety = {
        "schema": "tfg.go2.live-motion-safety.v1",
        "updated_at": updated_at,
    }
    signed_safety = LiveSafetyAuthoritySigner(
        active_key,
        producer_id=producer_id,
    ).sign(live_safety, sequence=1)
    LiveSafetyAuthorityVerifier(
        keys,
        expected_producer_id=producer_id,
    ).verify(signed_safety)
    return "firma/verificacion local de telemetria y motion-safety valida"


def check_command_set_approval() -> str:
    expected_profile = ACTUATING_TARGET_PROFILES.get(target_mode)
    if expected_profile is None:
        raise RuntimeError(f"perfil actuante desconocido: {target_mode}")
    raw_path = os.environ.get("TFG_GO2_COMMAND_SET_APPROVAL_PATH", "").strip()
    if not raw_path:
        raise RuntimeError("falta TFG_GO2_COMMAND_SET_APPROVAL_PATH")
    approval = validate_command_set_approval(
        Path(raw_path).expanduser().resolve(),
        allowlist_path=DEFAULT_ACTION_ALLOWLIST_PATH,
        expected_command_set="go2_sport_mode_2026_06",
        expected_api_ids={"StopMove": SDK2_API_IDS["StopMove"], "Move": SDK2_API_IDS["Move"]},
        expected_profile=expected_profile,
        repo_root=repo_root,
    )
    state["approval"] = approval
    return "aprobacion, allowlist y evidencia StopMove/Move vigentes"


def check_robot_identity_config() -> str:
    approval = state.get("approval")
    if not isinstance(approval, dict):
        raise RuntimeError("depende de command_set_approval valida")
    ObservedRobotIdentityLatch(
        approval.get("robot", {}),
        salt=b"tfg-go2-static-shape-check",
        required_samples=2,
    )

    identity_gate = build_identity_gate(BridgeRuntimeConfig.from_env())
    identity_snapshot = identity_gate.snapshot()
    if (
        identity_snapshot.get("configured") is not True
        or identity_snapshot.get("configuration_state") != "ready"
    ):
        raise RuntimeError(
            "la aprobacion e identidad privada no construyen un gate listo"
        )

    runtime_source = Path(inspect.getsourcefile(command_bridge_node) or "")
    runtime_tree = ast.parse(
        runtime_source.read_text(encoding="utf-8"),
        filename=str(runtime_source),
    )

    def calls_symbol(tree: ast.AST, symbol: str) -> bool:
        return any(
            isinstance(node, ast.Call)
            and (
                (isinstance(node.func, ast.Name) and node.func.id == symbol)
                or (isinstance(node.func, ast.Attribute) and node.func.attr == symbol)
            )
            for node in ast.walk(tree)
        )

    identity_latch_is_called = calls_symbol(runtime_tree, "ObservedRobotIdentityLatch")
    identity_publisher_is_called = calls_symbol(runtime_tree, "IdentityCheckedPublisher")
    identity_safety_is_called = calls_symbol(runtime_tree, "IdentityCheckedSafetyProvider")
    wrapper_main = next(
        (
            node
            for node in runtime_tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == "main"
        ),
        None,
    )
    wrapper_main_calls_create = bool(
        wrapper_main is not None and calls_symbol(wrapper_main, "create_ros_node")
    )
    approval_tool = repo_root / "tools" / "go2_command_set_approval.py"
    approval_tree = ast.parse(
        approval_tool.read_text(encoding="utf-8"),
        filename=str(approval_tool),
    )
    canonical_identity_is_called = calls_symbol(
        approval_tree,
        "pseudonymize_lowstate_serial",
    )
    missing_bindings: list[str] = []
    if not canonical_identity_is_called:
        missing_bindings.append(
            "go2_command_set_approval.py no usa pseudonymize_lowstate_serial"
        )
    if not identity_latch_is_called:
        missing_bindings.append(
            "command_bridge_node no integra ObservedRobotIdentityLatch"
        )
    if not identity_publisher_is_called:
        missing_bindings.append("command_bridge_node no protege el publisher final")
    if not identity_safety_is_called:
        missing_bindings.append("command_bridge_node no compone live safety e identidad")
    if not wrapper_main_calls_create:
        missing_bindings.append("command_bridge_node.main no instancia el wrapper")
    if missing_bindings:
        raise RuntimeError(
            "; ".join(missing_bindings) + "; SDK2 queda bloqueado antes de abrir canal"
        )
    return "identidad lowstate-u32 configurada y enlazada al wrapper gestionado"


def check_physical_completion_calibration() -> str:
    expected_profile = ACTUATING_TARGET_PROFILES.get(target_mode)
    if expected_profile is None:
        raise RuntimeError(f"perfil actuante desconocido: {target_mode}")
    raw_path = os.environ.get(
        "TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_PATH", ""
    ).strip()
    if not raw_path:
        raise RuntimeError(
            "falta TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_PATH"
        )
    approval = state.get("approval")
    robot = approval.get("robot") if isinstance(approval, dict) else None
    robot_identity = robot.get("identity") if isinstance(robot, dict) else None
    if not isinstance(robot_identity, str):
        raise RuntimeError("la calibracion depende de command_set_approval valida")
    policy = load_physical_completion_policy(
        Path(raw_path),
        expected_profile=expected_profile,
        expected_robot_identity=robot_identity,
    )
    state["physical_completion_policy"] = policy
    return (
        "artefacto firmado, evidencia rehasheada y enlazado a perfil/robot; "
        f"predicate={policy.calibration_id}"
    )


checked("gate_report_v2", check_gate_report)
checked("evidence_integrity", check_evidence_integrity)
checked("authority_keys", check_authority)
checked("telemetry_attestation", check_telemetry_attestation)
checked("command_set_approval", check_command_set_approval)
checked("robot_identity_config", check_robot_identity_config)
checked("physical_completion_calibration", check_physical_completion_calibration)

for name, passed, detail in results:
    stream = sys.stdout if passed else sys.stderr
    print(f"[{'PASS' if passed else 'FAIL'}] {name}: {detail}", file=stream)

failed = [name for name, passed, _detail in results if not passed]
if failed:
    raise SystemExit(
        "[FAIL] Preflight SDK2 local incompleto; no se cargo ROS ni se abrio red: "
        + ", ".join(failed)
    )
print("[PASS] Preflight SDK2 local completo; no se cargo ROS ni se abrio red.")
PY
}

if [[ "$backend" == "sdk2" ]]; then
  run_sdk2_static_preflight
elif [[ "$preflight_only" == "1" ]]; then
  printf '[FAIL] --preflight-only exige --sdk2 --armed y un perfil actuante.\n' >&2
  exit 2
fi

if [[ "$preflight_only" == "1" ]]; then
  exit 0
fi

# Entorno ROS nativo y SDK vendorizado. No se instala ni descarga nada al arrancar.
# Esta frontera se alcanza solo despues del preflight local SDK2.
# shellcheck disable=SC1091
source "$repo_root/scripts/source_ros_env.sh"

"$python_bin" - "$repo_root" "$backend" "$gate_report" "$target_mode" <<'PY'
from __future__ import annotations

import importlib
import sys
from pathlib import Path

repo_root = Path(sys.argv[1]).resolve()
expected_venv = (repo_root / ".venv").resolve()
active_venv = Path(sys.prefix).resolve()
if active_venv != expected_venv or sys.prefix == sys.base_prefix:
    raise SystemExit(
        f"[FAIL] Python fuera de la .venv del repo: prefix={active_venv} "
        f"expected={expected_venv}"
    )

for module_name in (
    "rclpy",
    "std_msgs.msg",
    "go2_bridge.command_bridge_node",
    "go2_bridge.action_state_adapter_node",
):
    importlib.import_module(module_name)

backend = sys.argv[2]
if backend == "sdk2":
    importlib.import_module("unitree_sdk2py.core.channel")
    importlib.import_module("unitree_sdk2py.go2.sport.sport_client")
    print(f"[PASS] Imports ROS2/SDK2 validos para {sys.argv[4]}")
else:
    print("[PASS] Imports ROS2 y bridge validados en la .venv del repo")
PY

if [[ "$pid_file" == "$adapter_pid_file" ]]; then
  printf '[FAIL] Bridge y action-state adapter requieren PID files distintos: %s\n' "$pid_file" >&2
  exit 2
fi

mkdir -p \
  "$(dirname "$pid_file")" \
  "$(dirname "$adapter_pid_file")" \
  "$(dirname "$lock_file")"
if ! command -v flock >/dev/null 2>&1; then
  printf '[FAIL] Se necesita flock para gestionar una unica instancia del bridge.\n' >&2
  exit 2
fi
exec {bridge_lock_fd}>"$lock_file"
if ! flock -n "$bridge_lock_fd"; then
  printf '[FAIL] Ya hay un command bridge gestionado (lock=%s).\n' "$lock_file" >&2
  exit 1
fi

remove_owned_pid_file() {
  local owned_pid_file="$1"
  local owned_pid="$2"
  local recorded_pid=""
  if [[ -n "$owned_pid" && -f "$owned_pid_file" ]]; then
    IFS= read -r recorded_pid <"$owned_pid_file" || true
    if [[ "$recorded_pid" == "$owned_pid" ]]; then
      rm -f "$owned_pid_file"
    fi
  fi
}

remove_owned_pid_files() {
  remove_owned_pid_file "$pid_file" "$bridge_pid"
  remove_owned_pid_file "$adapter_pid_file" "$adapter_pid"
  [[ -z "$bridge_pid_tmp" ]] || rm -f "$bridge_pid_tmp"
  [[ -z "$adapter_pid_tmp" ]] || rm -f "$adapter_pid_tmp"
}

signal_managed_children() {
  local managed_pid=""
  for managed_pid in "$bridge_pid" "$adapter_pid"; do
    if [[ -n "$managed_pid" ]] && kill -0 "$managed_pid" 2>/dev/null; then
      kill -TERM "$managed_pid" 2>/dev/null || true
    fi
  done
}

cleanup() {
  local exit_code=$?
  trap - EXIT INT TERM HUP
  signal_managed_children
  [[ -z "$bridge_pid" ]] || wait "$bridge_pid" 2>/dev/null || true
  [[ -z "$adapter_pid" ]] || wait "$adapter_pid" 2>/dev/null || true
  remove_owned_pid_files
  exit "$exit_code"
}

trap cleanup EXIT
trap signal_managed_children INT TERM HUP

printf '[TFG] Go2 command bridge backend=%s armed=%s interface=%s sdk2_domain=%s ros_domain=%s rmw=%s\n' \
  "$backend" "$armed" "${interface:-n/a}" "$domain" \
  "${ROS_DOMAIN_ID:-0}" "${RMW_IMPLEMENTATION:-default}"
"$python_bin" -m "$bridge_module" &
bridge_pid=$!
bridge_pid_tmp="${pid_file}.$$"
printf '%s\n' "$bridge_pid" >"$bridge_pid_tmp"
mv -f "$bridge_pid_tmp" "$pid_file"
bridge_pid_tmp=""
printf '[TFG] Bridge gestionado pid=%s pid_file=%s\n' "$bridge_pid" "$pid_file"

if [[ "$backend" == "sdk2" ]]; then
  "$python_bin" -m "$adapter_module" \
    --ros-args -p "target_mode:=$target_mode" &
  adapter_pid=$!
  adapter_pid_tmp="${adapter_pid_file}.$$"
  printf '%s\n' "$adapter_pid" >"$adapter_pid_tmp"
  mv -f "$adapter_pid_tmp" "$adapter_pid_file"
  adapter_pid_tmp=""
  printf '[TFG] Action-state adapter read-only gestionado pid=%s pid_file=%s\n' \
    "$adapter_pid" "$adapter_pid_file"
fi

set +e
if [[ -z "$adapter_pid" ]]; then
  wait "$bridge_pid"
  group_rc=$?
else
  finished_pid=""
  wait -n -p finished_pid "$bridge_pid" "$adapter_pid"
  group_rc=$?
  sibling_pid="$adapter_pid"
  sibling_name="action-state adapter"
  if [[ "$finished_pid" == "$adapter_pid" ]]; then
    sibling_pid="$bridge_pid"
    sibling_name="command bridge"
    if ((group_rc == 0)); then
      printf '[FAIL] Action-state adapter termino antes que el command bridge.\n' >&2
      group_rc=1
    fi
  fi
  sibling_was_running="0"
  if kill -0 "$sibling_pid" 2>/dev/null; then
    sibling_was_running="1"
    kill -TERM "$sibling_pid" 2>/dev/null || true
  fi
  wait "$sibling_pid"
  sibling_rc=$?
  if ((group_rc == 0 && sibling_was_running == 0 && sibling_rc != 0)); then
    printf '[FAIL] %s fallo durante la parada gestionada (rc=%s).\n' \
      "$sibling_name" "$sibling_rc" >&2
    group_rc=$sibling_rc
  fi
fi
set -e
exit "$group_rc"
