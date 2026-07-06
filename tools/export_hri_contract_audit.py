from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_DIR = REPO_ROOT / "var" / "reports" / "hri_contract_audit"
PYTHONPATHS = (
    REPO_ROOT / "ros2_ws" / "src" / "apps" / "voice_gateway",
    REPO_ROOT / "ros2_ws" / "src" / "core" / "intent_parser",
    REPO_ROOT / "ros2_ws" / "src" / "core" / "safety_supervisor",
    REPO_ROOT / "ros2_ws" / "src" / "core" / "task_manager",
    REPO_ROOT / "ros2_ws" / "src" / "mocks" / "mock_hw",
    # voice_gateway.app importa .scan_first, que importa perception_bridge.scan_gate:
    # sin esta ruta el comando documentado `--check` standalone falla con
    # ModuleNotFoundError. Coherente con tools/evaluate_hri_utterances.py.
    REPO_ROOT / "ros2_ws" / "src" / "bridges" / "perception_bridge",
)


def _configure_imports() -> None:
    repo_text = str(REPO_ROOT)
    if repo_text not in sys.path:
        sys.path.insert(0, repo_text)
    for path in reversed(PYTHONPATHS):
        path_text = str(path)
        if path_text not in sys.path:
            sys.path.insert(0, path_text)


def _build_client(output_dir: Path):
    _configure_imports()

    from tools.asgi_sync_client import ASGISyncClient as TestClient
    from voice_gateway.app import create_app
    from voice_gateway.config import get_settings

    smoke_root = output_dir / "_runtime"
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=smoke_root / "command_log.jsonl",
        activity_root=smoke_root / "activity",
        diagnostics_root=smoke_root / "diagnostics",
    )
    return TestClient(create_app(settings))


def _request_json(client: Any, path: str) -> dict[str, Any]:
    response = client.get(path)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise RuntimeError(f"{path} did not return a JSON object")
    return payload


def _bucket_status(text: str) -> str:
    normalized = text.lower()
    if "bloque" in normalized or "no usar" in normalized:
        return "blocked"
    if (
        "pendiente" in normalized
        or "valid" in normalized
        or "habilitable" in normalized
    ):
        return "gated"
    if "permitido" in normalized or "ejecutable" in normalized:
        return "available"
    return "documented"


def _escape_cell(value: object) -> str:
    text = str(value).replace("\n", " ").replace("|", "/")
    return " ".join(text.split())


def _action_rows(audit: dict[str, Any]) -> list[str]:
    rows = [
        "| Action | Target | Safety | SIM | SAFE | MICRO | MAPPED | ARM | FULL | Example |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for action in audit.get("actions", []):
        profiles = action.get("profile_buckets", {})
        examples = action.get("examples", [])
        rows.append(
            "| "
            + " | ".join(
                [
                    _escape_cell(action.get("action", "")),
                    _escape_cell(action.get("target", "")),
                    _escape_cell(action.get("safety", "")),
                    _escape_cell(profiles.get("simulation", "")),
                    _escape_cell(profiles.get("lab_safe", "")),
                    _escape_cell(profiles.get("lab_micro", "")),
                    _escape_cell(profiles.get("lab_mapped", "")),
                    _escape_cell(profiles.get("lab_arm", "")),
                    _escape_cell(profiles.get("lab_full", "")),
                    _escape_cell(examples[0] if examples else ""),
                ]
            )
            + " |"
        )
    return rows


def _object_rows(audit: dict[str, Any]) -> list[str]:
    rows = [
        "| Object class | Risk | Allowed | Blocked | Reason |",
        "|---|---|---|---|---|",
    ]
    for item in audit.get("object_affordance_matrix", []):
        rows.append(
            "| "
            + " | ".join(
                [
                    _escape_cell(item.get("object_class", "")),
                    _escape_cell(item.get("risk", "")),
                    _escape_cell(", ".join(item.get("allowed_actions", []))),
                    _escape_cell(", ".join(item.get("blocked_actions", []))),
                    _escape_cell(item.get("reason", "")),
                ]
            )
            + " |"
        )
    return rows


def _profile_summary_rows(audit: dict[str, Any]) -> list[str]:
    rows = [
        "| Profile | Available | Pending | Blocked | Documented |",
        "|---|---:|---:|---:|---:|",
    ]
    for profile, summary in audit.get("profile_summary", {}).items():
        rows.append(
            "| "
            + " | ".join(
                [
                    _escape_cell(profile),
                    _escape_cell(summary.get("available", 0)),
                    _escape_cell(summary.get("pending", 0)),
                    _escape_cell(summary.get("blocked", 0)),
                    _escape_cell(summary.get("documented", 0)),
                ]
            )
            + " |"
        )
    return rows


def _render_markdown(
    *,
    audit: dict[str, Any],
    action_contract: dict[str, Any],
    capabilities: dict[str, Any],
    generated_at: str,
) -> str:
    checks = audit.get("readiness_checks", {})
    failed_checks = [name for name, passed in checks.items() if not passed]
    coverage = audit.get("playbook_coverage", {})
    profile_summary = "\n".join(_profile_summary_rows(audit))
    action_rows = "\n".join(_action_rows(audit))
    object_rows = "\n".join(_object_rows(audit))
    capability_groups = capabilities.get("groups", [])
    group_lines = "\n".join(
        f"- `{_escape_cell(group.get('id', ''))}`: {_escape_cell(group.get('label', ''))}"
        for group in capability_groups
        if isinstance(group, dict)
    )
    return f"""# HRI action contract audit

Generated: `{generated_at}`

Source endpoints:

- `/api/action-contract`
- `/api/hri-contract-audit`
- `/api/assistant-capabilities`

## Readiness

- Ready: `{audit.get("ready")}`
- Closed world: `{audit.get("closed_world")}`
- External model: `{audit.get("external_model")}`
- Contract version: `{action_contract.get("version")}`
- Audit version: `{audit.get("version")}`
- Total executable actions: `{audit.get("total_actions")}`
- Total object classes: `{audit.get("total_object_classes")}`
- Dialogue playbooks: `{coverage.get("scenario_count")}`
- Failed checks: `{", ".join(failed_checks) if failed_checks else "none"}`

## Profile Summary

{profile_summary}

## Capability Groups

{group_lines}

## Action Matrix

{action_rows}

## Object Affordance Matrix

{object_rows}
"""


def _validate_payload(audit: dict[str, Any], action_contract: dict[str, Any]) -> None:
    errors: list[str] = []
    if audit.get("ready") is not True:
        errors.append("audit.ready is not true")
    if audit.get("external_model") != "disabled":
        errors.append("external model must remain disabled")
    if int(audit.get("total_actions", 0)) < 23:
        errors.append("expected at least 23 executable actions")
    required_profiles = {
        "simulation",
        "lab_safe",
        "lab_micro",
        "lab_mapped",
        "lab_arm",
        "lab_full",
    }
    for action in action_contract.get("actions", []):
        name = action.get("action")
        profiles = action.get("profiles", {})
        if not action.get("examples"):
            errors.append(f"{name}: missing examples")
        if not isinstance(profiles, dict) or not required_profiles <= set(profiles):
            errors.append(f"{name}: incomplete profile matrix")
        if not action.get("adapter"):
            errors.append(f"{name}: missing adapter")
    profile_summary = audit.get("profile_summary", {})
    if not required_profiles <= set(profile_summary):
        errors.append("audit profile summary missing required profiles")
    lab_safe = profile_summary.get("lab_safe", {})
    if int(lab_safe.get("blocked", 0)) < 10:
        errors.append("lab_safe must keep broad movement/manipulation blocked")
    if errors:
        raise RuntimeError("; ".join(errors))


def export_audit(output_dir: Path, *, check: bool) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    client = _build_client(output_dir)
    audit = _request_json(client, "/api/hri-contract-audit")
    action_contract = _request_json(client, "/api/action-contract")
    capabilities = _request_json(client, "/api/assistant-capabilities")
    if check:
        _validate_payload(audit, action_contract)

    generated_at = datetime.now().strftime("%Y%m%d-%H%M%S")
    snapshot = {
        "generated_at": generated_at,
        "action_contract": action_contract,
        "hri_contract_audit": audit,
        "assistant_capabilities": capabilities,
    }
    markdown = _render_markdown(
        audit=audit,
        action_contract=action_contract,
        capabilities=capabilities,
        generated_at=generated_at,
    )
    json_path = output_dir / f"{generated_at}.json"
    md_path = output_dir / f"{generated_at}.md"
    latest_json = output_dir / "latest.json"
    latest_md = output_dir / "latest.md"
    json_text = json.dumps(snapshot, ensure_ascii=False, indent=2, sort_keys=True)
    json_path.write_text(json_text + "\n", encoding="utf-8")
    latest_json.write_text(json_text + "\n", encoding="utf-8")
    md_path.write_text(markdown, encoding="utf-8")
    latest_md.write_text(markdown, encoding="utf-8")
    return {
        "json": json_path,
        "markdown": md_path,
        "latest_json": latest_json,
        "latest_markdown": latest_md,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Export the HRI action/profile/object audit without opening GUI or ROS.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help=f"Directory for JSON and Markdown reports (default: {DEFAULT_OUTPUT_DIR})",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Fail if the closed contract is not ready or profile coverage is incomplete.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    os.environ.setdefault("VOICE_GATEWAY_TRANSCRIBER", "mock")
    os.environ.setdefault("VOICE_GATEWAY_USE_ROS_ORCHESTRATOR", "0")
    paths = export_audit(args.output_dir, check=args.check)
    print("[PASS] HRI contract audit exported")
    for name, path in paths.items():
        print(f"{name}: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
