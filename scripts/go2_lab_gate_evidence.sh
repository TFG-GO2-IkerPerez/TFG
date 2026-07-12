#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

exec "$python_bin" - "$repo_root" "$@" <<'PY'
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


RECORD_VERSION = "2026.05.go2-gate-evidence-v1"
SESSION_VERSION = "2026.05.go2-gate-session-v1"
REPORT_VERSION = "2026.05.go2-gate-report-v1"
SESSION_PATTERN = re.compile(r"^[A-Za-z0-9._-]+$")
DEFAULT_SAFE_PROFILE = "HARDWARE_SAFE_LAB"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=True) + "\n",
        encoding="utf-8",
    )


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def fail(message: str) -> None:
    raise SystemExit(f"[FAIL] {message}")


def normalize_profile_name(value: str) -> str:
    return value.strip().upper()


def dedupe(sequence: list[str]) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()
    for item in sequence:
        if item in seen:
            continue
        seen.add(item)
        ordered.append(item)
    return ordered


repo_root = Path(sys.argv[1]).resolve()
evidence_root = Path(
    os.environ.get(
        "TFG_GO2_GATE_EVIDENCE_ROOT",
        str(repo_root / "var" / "go2_lab_safe" / "gate_evidence"),
    )
).resolve()
manifest_path = repo_root / "config" / "lab" / "go2_real_adapter_contract.json"
manifest = load_json(manifest_path)
gate_by_id = {
    str(item["id"]): item
    for item in manifest.get("activation_gates", [])
    if isinstance(item, dict) and item.get("id")
}
if not gate_by_id:
    fail("manifest sin activation_gates")

profile_by_name = {
    str(name): profile
    for name, profile in manifest.get("profiles", {}).items()
    if isinstance(profile, dict)
}
if not profile_by_name:
    fail("manifest sin perfiles Go2")

global_required_gates = dedupe(
    [
        str(gate_id)
        for gate_id in manifest.get("global_required_gates", [])
        if str(gate_id).strip()
    ]
)
if not global_required_gates:
    fail("manifest sin global_required_gates")

unknown_global_gates = sorted(
    gate_id for gate_id in global_required_gates if gate_id not in gate_by_id
)
if unknown_global_gates:
    fail(f"global_required_gates desconocidos en manifest: {unknown_global_gates}")


def profile_required_gates(profile_name: str) -> list[str]:
    profile = profile_by_name.get(profile_name)
    if profile is None:
        fail(f"perfil desconocido en manifest: {profile_name}")
    values = profile.get("required_runtime_gates", [])
    if not isinstance(values, list) or not values:
        fail(f"perfil sin required_runtime_gates explicito: {profile_name}")
    gate_ids = [str(value) for value in values if str(value).strip()]
    if len(gate_ids) != len(values):
        fail(f"perfil con gate vacio en required_runtime_gates: {profile_name}")
    if len(gate_ids) != len(set(gate_ids)):
        duplicates = sorted(
            {gate_id for gate_id in gate_ids if gate_ids.count(gate_id) > 1}
        )
        fail(
            "perfil con gates duplicados en required_runtime_gates: "
            f"{profile_name} -> {duplicates}"
        )
    unknown = sorted(gate_id for gate_id in gate_ids if gate_id not in gate_by_id)
    if unknown:
        fail(
            "perfil con gates desconocidos en required_runtime_gates: "
            f"{profile_name} -> {unknown}"
        )
    missing_global = sorted(
        gate_id for gate_id in global_required_gates if gate_id not in gate_ids
    )
    if missing_global:
        fail(
            "perfil sin gates globales obligatorios: "
            f"{profile_name} -> {missing_global}"
        )
    canonical_target = normalize_profile_name(
        str(profile.get("canonical_target_profile", profile_name))
    )
    if canonical_target != profile_name:
        fail(
            "perfil con canonical_target_profile incoherente: "
            f"{profile_name} -> {canonical_target}"
        )
    return gate_ids


for known_profile in sorted(profile_by_name):
    profile_required_gates(known_profile)


parser = argparse.ArgumentParser(
    description="Registra evidencia presencial Go2 sin habilitar publicacion fisica."
)
subparsers = parser.add_subparsers(dest="command", required=True)

init_parser = subparsers.add_parser(
    "init",
    help="Inicia una sesion de evidencia append-only.",
)
init_parser.add_argument("--session", required=True)
init_parser.add_argument("--operator", required=True)
init_parser.add_argument(
    "--profile",
    choices=sorted(profile_by_name),
    default=DEFAULT_SAFE_PROFILE,
    help=(
        "Perfil canonico de destino. SAFE es el valor por defecto; "
        "los perfiles actuantes deben declararse de forma explicita."
    ),
)
init_parser.add_argument("--note", default="")

record_parser = subparsers.add_parser(
    "record",
    help="Anade evidencia explicita para un gate.",
)
record_parser.add_argument("--session", required=True)
record_parser.add_argument("--gate", required=True, choices=sorted(gate_by_id))
record_parser.add_argument("--status", required=True, choices=("PENDING", "PASS", "FAIL"))
record_parser.add_argument("--operator", required=True)
record_parser.add_argument("--witness", default="")
record_parser.add_argument("--evidence", default="")
record_parser.add_argument("--note", default="")

report_parser = subparsers.add_parser(
    "report",
    help="Resume la ultima evidencia de cada gate.",
)
report_parser.add_argument("--session")
report_parser.add_argument(
    "--profile",
    choices=sorted(profile_by_name),
    help="Perfil canonico de destino. Es obligatorio en perfiles actuantes.",
)

args = parser.parse_args(sys.argv[2:])
evidence_root.mkdir(parents=True, exist_ok=True)


def session_dir(session_id: str) -> Path:
    if not SESSION_PATTERN.fullmatch(session_id):
        fail(
            "session debe usar solo letras, numeros, punto, punto medio, "
            "subrayado o separador corto"
        )
    return evidence_root / session_id


def latest_session_id() -> str:
    sessions = [
        path for path in evidence_root.iterdir() if (path / "session.json").is_file()
    ]
    if not sessions:
        fail("no hay sesiones; ejecuta init primero")
    return max(
        sessions,
        key=lambda path: (path / "session.json").stat().st_mtime_ns,
    ).name


def load_session(directory: Path) -> dict[str, Any]:
    session_path = directory / "session.json"
    if not session_path.is_file():
        fail(f"sesion no inicializada: {directory.name}")
    session = load_json(session_path)
    if not isinstance(session, dict):
        fail(f"session.json invalido en {directory}")
    return session


def session_profile_name(session: dict[str, Any]) -> str:
    profile_name = normalize_profile_name(
        str(session.get("canonical_target_profile", DEFAULT_SAFE_PROFILE))
    )
    if profile_name not in profile_by_name:
        fail(f"perfil canonico de sesion desconocido: {profile_name}")
    return profile_name


def session_profile_is_actuating(session: dict[str, Any]) -> bool:
    return bool(profile_by_name[session_profile_name(session)].get("actuating", False))


def resolve_report_profile(*, requested_profile: str | None, session: dict[str, Any]) -> str:
    session_profile = session_profile_name(session)
    normalized_requested = (
        normalize_profile_name(requested_profile) if requested_profile else ""
    )
    if normalized_requested:
        if normalized_requested not in profile_by_name:
            fail(f"perfil de informe desconocido: {normalized_requested}")
        if normalized_requested != session_profile:
            fail(
                "perfil solicitado no coincide con la sesion: "
                f"{normalized_requested} != {session_profile}"
            )
        return normalized_requested
    if session_profile_is_actuating(session):
        fail(
            "report exige --profile explicito para perfiles actuantes; "
            f"sesion={session_profile}"
        )
    return session_profile


def latest_records_for_session(directory: Path) -> dict[str, dict[str, Any]]:
    records_path = directory / "records.jsonl"
    latest_records: dict[str, dict[str, Any]] = {}
    if not records_path.is_file():
        return latest_records
    for line in records_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        latest_records[str(record["gate_id"])] = record
    return latest_records


if args.command == "init":
    directory = session_dir(args.session)
    directory.mkdir(parents=True, exist_ok=True)
    session_path = directory / "session.json"
    if session_path.exists():
        fail(f"la sesion ya existe: {args.session}")
    selected_profile = normalize_profile_name(args.profile)
    required_gates = profile_required_gates(selected_profile)
    global_required_set = set(global_required_gates)
    profile_specific_gates = [
        gate_id for gate_id in required_gates if gate_id not in global_required_set
    ]
    payload = {
        "version": SESSION_VERSION,
        "session_id": args.session,
        "created_at": now_iso(),
        "operator": args.operator,
        "note": args.note,
        "canonical_target_profile": selected_profile,
        "profile_is_actuating": bool(
            profile_by_name[selected_profile].get("actuating", False)
        ),
        "policy": {
            "append_only_records": True,
            "control_publish_remains_disabled": True,
            "activation_effect": "none",
        },
        "manifest_version": manifest["version"],
        "global_required_gates": global_required_gates,
        "profile_required_gates": profile_specific_gates,
        "required_gates": required_gates,
    }
    write_json(session_path, payload)
    (directory / "records.jsonl").touch(exist_ok=True)
    print(f"[PASS] sesion de evidencia creada: {directory}")
    print("[INFO] Esta sesion no habilita publishers ni movimiento real.")
elif args.command == "record":
    directory = session_dir(args.session)
    load_session(directory)
    if args.status == "PASS":
        if not args.witness.strip():
            fail("PASS exige --witness")
        if not args.evidence.strip():
            fail("PASS exige --evidence")
        evidence_path = Path(args.evidence).expanduser().resolve()
        if not evidence_path.exists():
            fail(f"evidencia no encontrada: {evidence_path}")
    else:
        evidence_path = (
            Path(args.evidence).expanduser().resolve() if args.evidence else None
        )
    record = {
        "version": RECORD_VERSION,
        "session_id": args.session,
        "recorded_at": now_iso(),
        "gate_id": args.gate,
        "status": args.status,
        "operator": args.operator,
        "witness": args.witness,
        "evidence_path": str(evidence_path) if evidence_path else "",
        "note": args.note,
        "activation_effect": "none",
    }
    with (directory / "records.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=True) + "\n")
    print(f"[PASS] evidencia anadida: {args.gate}={args.status}")
    print("[INFO] El registro es informativo: publish_control sigue deshabilitado.")
elif args.command == "report":
    selected_session = args.session or latest_session_id()
    directory = session_dir(selected_session)
    session = load_session(directory)
    selected_profile = resolve_report_profile(
        requested_profile=args.profile,
        session=session,
    )
    selected_profile_data = profile_by_name[selected_profile]
    required_gate_ids = profile_required_gates(selected_profile)
    global_required_set = set(global_required_gates)
    profile_required_gates_only = [
        gate_id for gate_id in required_gate_ids if gate_id not in global_required_set
    ]
    latest_records = latest_records_for_session(directory)
    gates = []
    for gate_id, gate in gate_by_id.items():
        record = latest_records.get(gate_id)
        gates.append(
            {
                "id": gate_id,
                "required": gate["required"],
                "required_globally": gate_id in global_required_set,
                "required_for_profile": gate_id in required_gate_ids,
                "status": record["status"] if record else "PENDING",
                "latest_record": record,
            }
        )
    gates_by_id = {item["id"]: item for item in gates}
    global_gate_items = [gates_by_id[gate_id] for gate_id in global_required_gates]
    profile_gate_items = [
        gates_by_id[gate_id] for gate_id in profile_required_gates_only
    ]
    all_global_pass = all(item["status"] == "PASS" for item in global_gate_items)
    all_profile_pass = all(item["status"] == "PASS" for item in profile_gate_items)
    all_pass = all(gates_by_id[gate_id]["status"] == "PASS" for gate_id in required_gate_ids)
    report = {
        "version": REPORT_VERSION,
        "generated_at": now_iso(),
        "session": session,
        "canonical_target_profile": selected_profile,
        "profile": {
            "canonical_target_profile": selected_profile,
            "actuating": bool(selected_profile_data.get("actuating", False)),
            "explicit_report_profile_required": bool(
                selected_profile_data.get("actuating", False)
            ),
            "global_required_gates": global_required_gates,
            "profile_required_gates": profile_required_gates_only,
            "required_gate_ids": required_gate_ids,
        },
        "gates": gates,
        "global_gates": global_gate_items,
        "profile_gates": profile_gate_items,
        "all_required_global_gates_passed": all_global_pass,
        "all_required_profile_gates_passed": all_profile_pass,
        "all_required_evidence_passed": all_pass,
        "ready_for_adapter_implementation_review": all_pass,
        "control_publish_remains_disabled": True,
        "activation_effect": "none",
        "next_step": (
            "review evidence with supervisors before enabling the validated adapter profile"
            if all_pass
            else "complete supervised physical evidence"
        ),
    }
    report_path = directory / "report_latest.json"
    write_json(report_path, report)
    write_json(evidence_root / "report_latest.json", report)
    print(json.dumps(report, indent=2, ensure_ascii=True))
    print(f"[PASS] informe generado: {report_path}", file=sys.stderr)
    print("[INFO] El informe nunca activa control fisico.", file=sys.stderr)
PY
