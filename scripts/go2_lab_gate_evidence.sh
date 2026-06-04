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
SESSION_PATTERN = re.compile(r"^[A-Za-z0-9._-]+$")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def fail(message: str) -> None:
    raise SystemExit(f"[FAIL] {message}")


repo_root = Path(sys.argv[1]).resolve()
evidence_root = Path(
    os.environ.get(
        "TFG_GO2_GATE_EVIDENCE_ROOT",
        str(repo_root / "var" / "go2_lab_safe" / "gate_evidence"),
    )
).resolve()
manifest_path = repo_root / "config" / "lab" / "go2_real_adapter_contract.json"
manifest = load_json(manifest_path)
gate_by_id = {item["id"]: item for item in manifest["activation_gates"]}

parser = argparse.ArgumentParser(
    description="Registra evidencia presencial Go2 sin habilitar publicacion fisica."
)
subparsers = parser.add_subparsers(dest="command", required=True)

init_parser = subparsers.add_parser("init", help="Inicia una sesion de evidencia append-only.")
init_parser.add_argument("--session", required=True)
init_parser.add_argument("--operator", required=True)
init_parser.add_argument("--note", default="")

record_parser = subparsers.add_parser("record", help="Anade evidencia explicita para un gate.")
record_parser.add_argument("--session", required=True)
record_parser.add_argument("--gate", required=True, choices=sorted(gate_by_id))
record_parser.add_argument("--status", required=True, choices=("PENDING", "PASS", "FAIL"))
record_parser.add_argument("--operator", required=True)
record_parser.add_argument("--witness", default="")
record_parser.add_argument("--evidence", default="")
record_parser.add_argument("--note", default="")

report_parser = subparsers.add_parser("report", help="Resume la ultima evidencia de cada gate.")
report_parser.add_argument("--session")

args = parser.parse_args(sys.argv[2:])
evidence_root.mkdir(parents=True, exist_ok=True)


def session_dir(session_id: str) -> Path:
    if not SESSION_PATTERN.fullmatch(session_id):
        fail("session debe usar solo letras, numeros, punto, punto medio, subrayado o separador corto")
    return evidence_root / session_id


def latest_session_id() -> str:
    sessions = [path for path in evidence_root.iterdir() if (path / "session.json").is_file()]
    if not sessions:
        fail("no hay sesiones; ejecuta init primero")
    return max(sessions, key=lambda path: (path / "session.json").stat().st_mtime_ns).name


if args.command == "init":
    directory = session_dir(args.session)
    directory.mkdir(parents=True, exist_ok=True)
    session_path = directory / "session.json"
    if session_path.exists():
        fail(f"la sesion ya existe: {args.session}")
    payload = {
        "version": SESSION_VERSION,
        "session_id": args.session,
        "created_at": now_iso(),
        "operator": args.operator,
        "note": args.note,
        "policy": {
            "append_only_records": True,
            "control_publish_remains_disabled": True,
            "activation_effect": "none",
        },
        "manifest_version": manifest["version"],
        "required_gates": sorted(gate_by_id),
    }
    write_json(session_path, payload)
    (directory / "records.jsonl").touch(exist_ok=True)
    print(f"[PASS] sesion de evidencia creada: {directory}")
    print("[INFO] Esta sesion no habilita publishers ni movimiento real.")
elif args.command == "record":
    directory = session_dir(args.session)
    if not (directory / "session.json").is_file():
        fail(f"sesion no inicializada: {args.session}")
    if args.status == "PASS":
        if not args.witness.strip():
            fail("PASS exige --witness")
        if not args.evidence.strip():
            fail("PASS exige --evidence")
        evidence_path = Path(args.evidence).expanduser().resolve()
        if not evidence_path.exists():
            fail(f"evidencia no encontrada: {evidence_path}")
    else:
        evidence_path = Path(args.evidence).expanduser().resolve() if args.evidence else None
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
    session_path = directory / "session.json"
    if not session_path.is_file():
        fail(f"sesion no inicializada: {selected_session}")
    records_path = directory / "records.jsonl"
    latest_records: dict[str, dict[str, Any]] = {}
    if records_path.is_file():
        for line in records_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                record = json.loads(line)
                latest_records[record["gate_id"]] = record
    gates = []
    for gate_id, gate in sorted(gate_by_id.items()):
        record = latest_records.get(gate_id)
        gates.append(
            {
                "id": gate_id,
                "required": gate["required"],
                "status": record["status"] if record else "PENDING",
                "latest_record": record,
            }
        )
    all_pass = all(item["status"] == "PASS" for item in gates)
    report = {
        "version": "2026.05.go2-gate-report-v1",
        "generated_at": now_iso(),
        "session": load_json(session_path),
        "gates": gates,
        "all_required_evidence_passed": all_pass,
        "ready_for_adapter_implementation_review": all_pass,
        "control_publish_remains_disabled": True,
        "activation_effect": "none",
        "next_step": (
            "review evidence with supervisors before implementing a validated adapter"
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
