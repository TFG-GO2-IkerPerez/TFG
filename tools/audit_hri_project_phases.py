from __future__ import annotations

import argparse
import json
import re
import shlex
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_DIR = REPO_ROOT / "var" / "reports" / "hri_phase_audit"
MATRIX_PATH = REPO_ROOT / "config" / "hri" / "project_phase_matrix.json"
APP_PATH = (
    REPO_ROOT
    / "ros2_ws"
    / "src"
    / "apps"
    / "voice_gateway"
    / "voice_gateway"
    / "app.py"
)

ALLOWED_STATUS = {
    "CLOSED_OFFLINE",
    "CLOSED_SIMULATION_ONLY",
    "READY_READ_ONLY",
    "BLOCKED_PHYSICAL",
    "READY_PROTOCOL",
}
REQUIRED_PHASE_IDS = {
    "F0_project_reframe",
    "F1_stable_baseline",
    "F2_proactive_dialogue_graph",
    "F3_object_ontology_affordances",
    "F4_closed_language_router",
    "F5_simulation_hri_nav2",
    "F6_go2_safe_lab_readonly",
    "F7_go2_micro_motion_real",
    "F8_real_vision_aruco",
    "F9_real_d1_moveit",
    "F10_real_mapped_navigation",
    "F11_user_study_and_final_report",
}
PATH_PREFIXES = (
    "base fria/",
    "config/",
    "docs/",
    "env/",
    "ros2_ws/",
    "scripts/",
    "tests/",
    "tools/",
)


@dataclass(frozen=True)
class ReferenceAudit:
    raw: str
    kind: str
    valid: bool
    detail: str
    validation_status: str
    execution_claimed: bool = False
    deferred: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "raw": self.raw,
            "kind": self.kind,
            "valid": self.valid,
            "detail": self.detail,
            "validation_status": self.validation_status,
            "execution_claimed": self.execution_claimed,
            "deferred": self.deferred,
        }


def _read_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return payload


def _discover_api_routes() -> set[str]:
    if not APP_PATH.exists():
        return set()
    source = APP_PATH.read_text(encoding="utf-8")
    routes: set[str] = set()
    for method, route in re.findall(
        r"@app\.(get|post|put|delete|patch)\(\s*['\"]([^'\"]+)['\"]", source
    ):
        routes.add(f"{method.upper()} {route}")
    return routes


def _normalize_repo_reference(reference: str) -> str:
    return reference[2:] if reference.startswith("./") else reference


def audit_reference(reference: str, *, api_routes: set[str]) -> ReferenceAudit:
    raw = str(reference)
    normalized = _normalize_repo_reference(raw)
    lower = normalized.lower()

    if raw.startswith("GET /api/") or raw.startswith("POST /api/"):
        return ReferenceAudit(
            raw=raw,
            kind="api_route",
            valid=raw in api_routes,
            detail=(
                "route found in voice_gateway.app"
                if raw in api_routes
                else "route missing from voice_gateway.app"
            ),
            validation_status="RESOLVED" if raw in api_routes else "MISSING",
        )

    try:
        command_parts = shlex.split(normalized)
    except ValueError:
        command_parts = []
    if (
        command_parts
        and command_parts[0].startswith("scripts/")
        and command_parts[0].endswith(".sh")
    ):
        script_name = command_parts[0]
        path = REPO_ROOT / script_name
        return ReferenceAudit(
            raw=raw,
            kind="script_command",
            valid=path.exists(),
            detail=(
                f"{path.relative_to(REPO_ROOT)} exists; execution is not claimed"
                if path.exists()
                else "missing script path"
            ),
            validation_status="NOT_EXECUTED" if path.exists() else "MISSING",
        )

    if normalized.startswith(PATH_PREFIXES):
        path = REPO_ROOT / normalized
        return ReferenceAudit(
            raw=raw,
            kind="repo_path",
            valid=path.exists(),
            detail=(
                str(path.relative_to(REPO_ROOT))
                if path.exists()
                else "missing repo path"
            ),
            validation_status="RESOLVED" if path.exists() else "MISSING",
        )

    if normalized.startswith("baseline-"):
        return ReferenceAudit(
            raw=raw,
            kind="baseline_marker",
            valid=True,
            detail="declared release marker; availability is not verified by this audit",
            validation_status="UNVERIFIED_MARKER",
        )

    if lower.startswith("future "):
        return ReferenceAudit(
            raw=raw,
            kind="future_validation",
            valid=True,
            detail="explicitly future physical validation",
            validation_status="DEFERRED_PHYSICAL",
            deferred=True,
        )

    if lower.startswith("rosbag2 "):
        return ReferenceAudit(
            raw=raw,
            kind="physical_review",
            valid=True,
            detail="manual lab evidence review",
            validation_status="DEFERRED_PHYSICAL",
            deferred=True,
        )

    return ReferenceAudit(
        raw=raw,
        kind="free_text",
        valid=False,
        detail=(
            "unclassified reference; use a repo path, API route, baseline marker, "
            "future validation, or rosbag2 review"
        ),
        validation_status="UNCLASSIFIED",
    )


def _expect(condition: bool, message: str, errors: list[str]) -> None:
    if not condition:
        errors.append(message)


def audit_matrix(matrix: dict[str, Any]) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    api_routes = _discover_api_routes()

    policy = matrix.get("policy", {})
    phases = matrix.get("phases", [])
    if not isinstance(policy, dict):
        errors.append("policy must be an object")
        policy = {}
    if not isinstance(phases, list):
        errors.append("phases must be a list")
        phases = []

    ids = {str(phase.get("id", "")) for phase in phases if isinstance(phase, dict)}
    _expect(
        policy.get("external_llm_controls_robot") is False,
        "LLM must not control the robot",
        errors,
    )
    _expect(
        policy.get("hardware_motion_default") == "blocked",
        "hardware motion must remain blocked by default",
        errors,
    )
    _expect(
        policy.get("cyclonedds_required") is True,
        "CycloneDDS must remain required",
        errors,
    )
    _expect(len(ids) == len(phases), "phase ids must be unique", errors)
    _expect(
        REQUIRED_PHASE_IDS <= ids,
        f"missing required phases: {sorted(REQUIRED_PHASE_IDS - ids)}",
        errors,
    )

    phase_audits: list[dict[str, Any]] = []
    status_summary = {status: 0 for status in sorted(ALLOWED_STATUS)}
    for raw_phase in phases:
        if not isinstance(raw_phase, dict):
            errors.append("phase entry must be an object")
            continue
        phase_id = str(raw_phase.get("id", ""))
        status = str(raw_phase.get("status", ""))
        evidence_refs = [str(item) for item in raw_phase.get("evidence", [])]
        validation_refs = [str(item) for item in raw_phase.get("validation", [])]
        evidence = [
            audit_reference(item, api_routes=api_routes) for item in evidence_refs
        ]
        validation = [
            audit_reference(item, api_routes=api_routes) for item in validation_refs
        ]

        if status in status_summary:
            status_summary[status] += 1
        else:
            errors.append(f"{phase_id}: invalid status {status}")

        if not evidence:
            errors.append(f"{phase_id}: missing evidence references")
        if not validation:
            errors.append(f"{phase_id}: missing validation references")

        for item in evidence + validation:
            if not item.valid:
                errors.append(
                    f"{phase_id}: invalid {item.kind} reference {item.raw}: {item.detail}"
                )

        if status == "CLOSED_OFFLINE" and phase_id.startswith(
            ("F7_", "F8_", "F9_", "F10_")
        ):
            errors.append(
                f"{phase_id}: physical phase cannot be CLOSED_OFFLINE without robot validation"
            )
        if status == "BLOCKED_PHYSICAL" and not raw_phase.get("blocking_condition"):
            errors.append(f"{phase_id}: BLOCKED_PHYSICAL requires blocking_condition")
        if status == "CLOSED_SIMULATION_ONLY" and not raw_phase.get(
            "blocking_condition"
        ):
            errors.append(
                f"{phase_id}: CLOSED_SIMULATION_ONLY requires an explicit scope decision"
            )
        if (
            status == "READY_READ_ONLY"
            and "motion" in " ".join(evidence_refs + validation_refs).lower()
        ):
            warnings.append(
                f"{phase_id}: read-only phase references motion; review wording"
            )
        if status != "BLOCKED_PHYSICAL":
            future_refs = [
                item.raw
                for item in evidence + validation
                if item.kind in {"future_validation", "physical_review"}
            ]
            if future_refs and status != "READY_PROTOCOL":
                errors.append(
                    f"{phase_id}: future/physical review references only allowed in blocked/protocol phases"
                )

        phase_audits.append(
            {
                "id": phase_id,
                "title": raw_phase.get("title", ""),
                "status": status,
                "blocking_condition": raw_phase.get("blocking_condition", ""),
                "evidence": [item.as_dict() for item in evidence],
                "validation": [item.as_dict() for item in validation],
            }
        )

    return {
        "version": "2026.07.hri-project-phase-audit-v3",
        "matrix_version": matrix.get("version", ""),
        "generated_at": datetime.now().strftime("%Y%m%d-%H%M%S"),
        "ready": not errors,
        "readiness_scope": "matrix_and_reference_contract_only",
        "script_execution_claimed": False,
        "phase_completion_evidence_complete": False,
        "policy": {
            "closed_runtime": policy.get("closed_runtime"),
            "external_llm_controls_robot": policy.get("external_llm_controls_robot"),
            "cyclonedds_required": policy.get("cyclonedds_required"),
            "hardware_motion_default": policy.get("hardware_motion_default"),
        },
        "status_summary": status_summary,
        "hardware_motion_allowed": False,
        "api_routes_checked": sorted(
            route
            for route in api_routes
            if route.startswith("GET /api/") or route.startswith("POST /api/")
        ),
        "phases": phase_audits,
        "errors": errors,
        "warnings": warnings,
    }


def render_markdown(audit: dict[str, Any]) -> str:
    rows = [
        "| Phase | Status | Evidence | Validation | Blocking condition |",
        "|---|---|---:|---:|---|",
    ]
    for phase in audit["phases"]:
        rows.append(
            "| "
            + " | ".join(
                [
                    str(phase["id"]),
                    str(phase["status"]),
                    str(len(phase["evidence"])),
                    str(len(phase["validation"])),
                    " ".join(str(phase.get("blocking_condition", "")).split()),
                ]
            )
            + " |"
        )

    errors = "\n".join(f"- {item}" for item in audit["errors"]) or "- none"
    warnings = "\n".join(f"- {item}" for item in audit["warnings"]) or "- none"
    summary = audit["status_summary"]
    return f"""# HRI project phase audit

Generated: `{audit["generated_at"]}`

## Readiness

- Ready: `{audit["ready"]}`
- Readiness scope: `{audit["readiness_scope"]}`
- Script execution claimed: `{audit["script_execution_claimed"]}`
- Phase completion evidence complete: `{audit["phase_completion_evidence_complete"]}`
- Matrix version: `{audit["matrix_version"]}`
- Audit version: `{audit["version"]}`
- Hardware motion allowed: `{audit["hardware_motion_allowed"]}`
- CLOSED_OFFLINE: `{summary.get("CLOSED_OFFLINE", 0)}`
- READY_READ_ONLY: `{summary.get("READY_READ_ONLY", 0)}`
- BLOCKED_PHYSICAL: `{summary.get("BLOCKED_PHYSICAL", 0)}`
- READY_PROTOCOL: `{summary.get("READY_PROTOCOL", 0)}`

## Phase Matrix

{chr(10).join(rows)}

## Errors

{errors}

## Warnings

{warnings}
"""


def export_audit(output_dir: Path, *, check: bool) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    matrix = _read_json(MATRIX_PATH)
    audit = audit_matrix(matrix)
    if check and not audit["ready"]:
        raise RuntimeError("; ".join(audit["errors"]))

    latest_json = output_dir / "latest.json"
    latest_md = output_dir / "latest.md"
    latest_json.write_text(
        json.dumps(audit, indent=2, ensure_ascii=True) + "\n", encoding="utf-8"
    )
    latest_md.write_text(render_markdown(audit), encoding="utf-8")
    return {"json": latest_json, "markdown": latest_md}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit the HRI project phase matrix.")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument(
        "--check",
        action="store_true",
        help="fail when the matrix/reference contract is incomplete; scripts are not run",
    )
    args = parser.parse_args(argv)

    try:
        paths = export_audit(args.output_dir, check=args.check)
    except Exception as exc:
        print(f"[FAIL] {exc}", flush=True)
        return 1

    print(f"[PASS] HRI phase audit exported: {paths['json']}")
    print(f"[PASS] HRI phase audit markdown: {paths['markdown']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
