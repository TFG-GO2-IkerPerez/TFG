from __future__ import annotations

import argparse
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_ROOT = (
    REPO_ROOT / "var" / "control_center" / "evidence" / "lab_discovery"
)
REPORT_VERSION = "2026.06.lab-discovery-evidence-v1"
VALID_STATUSES = {"PASS", "FAIL", "UNKNOWN"}
REDACTION_TOKEN = "[REDACTED]"
SENSITIVE_KEY_RE = re.compile(
    r"\b([A-Z0-9_]*(?:API[_-]?KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL|AUTH|PRIVATE[_-]?KEY)[A-Z0-9_]*)\b"
    r"\s*[:=]\s*"
    r"(?:'[^']*'|\"[^\"]*\"|[^\s,\]\}\)]+)",
    re.IGNORECASE,
)
SECRET_VALUE_RES = (
    re.compile(r"\bsk-proj-[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
    re.compile(r"\bgh[pousr]_[0-9A-Za-z_]{20,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
)
CREDENTIAL_URI_RE = re.compile(r"(https?://[^:/\s]+:)[^@/\s]+(@)")


def sanitize_text(text: str) -> str:
    redacted = CREDENTIAL_URI_RE.sub(r"\1" + REDACTION_TOKEN + r"\2", text)
    redacted = SENSITIVE_KEY_RE.sub(
        lambda match: f"{match.group(1)}={REDACTION_TOKEN}", redacted
    )
    for pattern in SECRET_VALUE_RES:
        redacted = pattern.sub(REDACTION_TOKEN, redacted)
    return redacted


def _now() -> datetime:
    return datetime.now().astimezone()


def _timestamp_for_path(value: datetime) -> str:
    return value.strftime("%Y%m%d-%H%M%S")


def default_output_dir(now: datetime | None = None) -> Path:
    value = now or _now()
    return DEFAULT_OUTPUT_ROOT / _timestamp_for_path(value)


def _absolute_path(path: Path) -> Path:
    try:
        return path.resolve(strict=False)
    except OSError:
        return path.absolute()


def _shorten(text: str, *, limit: int = 240) -> str:
    clean = " ".join(sanitize_text(text).strip().split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 3].rstrip() + "..."


def _observation(
    status: str,
    value: Any,
    *,
    evidence: str = "",
    explanation: str = "",
) -> dict[str, Any]:
    if status not in VALID_STATUSES:
        raise ValueError(f"invalid status: {status}")
    return {
        "status": status,
        "value": value,
        "evidence": _shorten(evidence) if evidence else "",
        "explanation": explanation,
    }


def _matching_lines(lines: list[str], patterns: tuple[str, ...]) -> list[str]:
    matches: list[str] = []
    for line in lines:
        for pattern in patterns:
            if re.search(pattern, line, flags=re.IGNORECASE):
                matches.append(line)
                break
    return matches


def _first_matching_line(lines: list[str], patterns: tuple[str, ...]) -> str | None:
    matches = _matching_lines(lines, patterns)
    return matches[0] if matches else None


def _last_matching_line(lines: list[str], patterns: tuple[str, ...]) -> str | None:
    matches = _matching_lines(lines, patterns)
    return matches[-1] if matches else None


def _boolean_check(
    *,
    lines: list[str],
    success_patterns: tuple[str, ...],
    failure_patterns: tuple[str, ...],
    success_explanation: str,
    failure_explanation: str,
    unknown_explanation: str,
) -> dict[str, Any]:
    failure_line = _first_matching_line(lines, failure_patterns)
    if failure_line:
        return _observation(
            "FAIL",
            False,
            evidence=failure_line,
            explanation=failure_explanation,
        )

    success_line = _last_matching_line(lines, success_patterns)
    if success_line:
        return _observation(
            "PASS",
            True,
            evidence=success_line,
            explanation=success_explanation,
        )

    return _observation("UNKNOWN", None, explanation=unknown_explanation)


def _parse_int_marker(
    lines: list[str],
    patterns: tuple[str, ...],
    *,
    explanation: str,
    unknown_explanation: str,
) -> dict[str, Any]:
    for line in lines:
        for pattern in patterns:
            match = re.search(pattern, line, flags=re.IGNORECASE)
            if not match:
                continue
            try:
                value = int(match.group(1))
            except (TypeError, ValueError):
                continue
            return _observation(
                "PASS",
                value,
                evidence=line,
                explanation=explanation,
            )
    return _observation("UNKNOWN", None, explanation=unknown_explanation)


def _parse_scenario(lines: list[str]) -> dict[str, Any]:
    patterns = (
        r"\b(?:scenario|escenario)\s*[=:]\s*([A-Za-z0-9_.-]+)",
        r"--scenario\s+([A-Za-z0-9_.-]+)",
        r"\bSmoke\s+([A-Za-z0-9_.-]+)\s+HRI\b",
    )
    for line in lines:
        for pattern in patterns:
            match = re.search(pattern, line, flags=re.IGNORECASE)
            if match:
                return _observation(
                    "PASS",
                    match.group(1),
                    evidence=line,
                    explanation="Scenario marker found in the smoke log.",
                )
        if "lab_discovery" in line:
            return _observation(
                "PASS",
                "lab_discovery",
                evidence=line,
                explanation="lab_discovery marker found in the smoke log.",
            )
    return _observation(
        "UNKNOWN",
        None,
        explanation="No scenario marker was found in the smoke log.",
    )


def _parse_log_timestamp(lines: list[str]) -> tuple[str | None, str]:
    timestamp_re = re.compile(
        r"\b(\d{4}-\d{2}-\d{2}(?:[T ][0-9]{2}:[0-9]{2}:[0-9]{2}"
        r"(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?)\b"
    )
    for line in lines:
        match = timestamp_re.search(line)
        if match:
            return match.group(1), "log_timestamp"
    return None, "none"


def _parse_smoke_status(lines: list[str]) -> dict[str, Any]:
    failure_lines = _matching_lines(
        lines,
        (
            r"\[FAIL\]",
            r"\bFAIL:",
            r"Traceback \(most recent call last\)",
        ),
    )
    if failure_lines:
        return _observation(
            "FAIL",
            "FAIL",
            evidence=failure_lines[0],
            explanation="At least one failure marker appears in the smoke log.",
        )

    final_pass = _last_matching_line(
        lines,
        (
            r"\[PASS\]\s*Smoke lab_discovery HRI completo",
            r"Smoke lab_discovery HRI completo",
        ),
    )
    if final_pass:
        return _observation(
            "PASS",
            "PASS",
            evidence=final_pass,
            explanation="The final lab_discovery completion marker was found.",
        )

    any_pass = _last_matching_line(lines, (r"\[PASS\]", r"\bPASS:"))
    if any_pass:
        return _observation(
            "UNKNOWN",
            "UNKNOWN",
            evidence=any_pass,
            explanation=(
                "Partial PASS markers were found, but the final smoke completion "
                "marker is missing."
            ),
        )

    return _observation(
        "UNKNOWN",
        "UNKNOWN",
        explanation="No PASS or FAIL marker was found in the smoke log.",
    )


def _empty_report(
    *,
    generated_at: datetime,
    smoke_log: Path | None,
    reason: str,
    exists: bool,
) -> dict[str, Any]:
    log_path = None if smoke_log is None else str(_absolute_path(smoke_log))
    unknown = _observation("UNKNOWN", None, explanation=reason)
    checks = {
        "orbital_inventory_ready_without_turn": dict(unknown),
        "scan_first_blocked": dict(unknown),
        "explore_environment_completed": dict(unknown),
        "duplicate_disambiguation": dict(unknown),
        "visual_target_navigation": dict(unknown),
        "final_stop_cleaned_processes": dict(unknown),
    }
    fields = {
        "smoke_result": _observation("UNKNOWN", "UNKNOWN", explanation=reason),
        "seed": dict(unknown),
        "scenario": dict(unknown),
        "object_inventory_count": dict(unknown),
    }
    return {
        "version": REPORT_VERSION,
        "generated_at": generated_at.isoformat(timespec="seconds"),
        "status": "UNKNOWN",
        "log": {
            "path": log_path,
            "provided": smoke_log is not None,
            "exists": exists,
            "date": None,
            "date_source": "none",
            "read_error": reason,
        },
        "fields": fields,
        "checks": checks,
        "failure_lines": [],
        "notes": [sanitize_text(reason)],
    }


def parse_smoke_log(
    smoke_log: Path | None, *, generated_at: datetime | None = None
) -> dict[str, Any]:
    generated = generated_at or _now()
    if smoke_log is None:
        return _empty_report(
            generated_at=generated,
            smoke_log=None,
            reason="No --smoke-log was provided; all smoke-derived fields are UNKNOWN.",
            exists=False,
        )

    log_path = _absolute_path(smoke_log)
    if not log_path.exists():
        return _empty_report(
            generated_at=generated,
            smoke_log=log_path,
            reason="The provided smoke log does not exist; all smoke-derived fields are UNKNOWN.",
            exists=False,
        )

    try:
        text = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return _empty_report(
            generated_at=generated,
            smoke_log=log_path,
            reason=sanitize_text(f"The provided smoke log could not be read: {exc}"),
            exists=True,
        )

    raw_lines = text.splitlines()
    lines = [sanitize_text(line) for line in raw_lines]
    log_timestamp, timestamp_source = _parse_log_timestamp(lines)
    stat = log_path.stat()
    modified_at = (
        datetime.fromtimestamp(stat.st_mtime).astimezone().isoformat(timespec="seconds")
    )
    log_date = log_timestamp or modified_at
    date_source = timestamp_source if log_timestamp else "file_mtime"

    fields = {
        "smoke_result": _parse_smoke_status(lines),
        "seed": _parse_int_marker(
            lines,
            (
                r"\b(?:Semilla|seed)\s*[=:]\s*(-?\d+)",
                r"\bTFG_DISCOVERY_SEED\s*[=:]\s*(-?\d+)",
            ),
            explanation="Discovery seed marker found in the smoke log.",
            unknown_explanation="No discovery seed marker was found in the smoke log.",
        ),
        "scenario": _parse_scenario(lines),
        "object_inventory_count": _parse_int_marker(
            lines,
            (
                r"\b(?:objetos|objects)\s*[=:]\s*(\d+)",
                r"\b(?:detections|detecciones)\s*[=:]\s*(\d+)",
                r"\b(?:inventariad[oa]s?|inventory(?: objects| count)?)\s*[=:]\s*(\d+)",
                r"\b(\d+)\s+(?:objetos|objects|detecciones|detections)\b",
            ),
            explanation=(
                "Object count marker found in the smoke log. In current smoke "
                "logs this usually comes from the configured lab_discovery "
                "inventory size."
            ),
            unknown_explanation=(
                "No object inventory count marker was found in the smoke log."
            ),
        ),
    }

    checks = {
        "orbital_inventory_ready_without_turn": _boolean_check(
            lines=lines,
            success_patterns=(
                r"orbital_inventory_ready_without_turn",
                r"PASS:.*inventario orbital inicial listo sin giro",
                r"PASS:.*inventario orbital.*base",
            ),
            failure_patterns=(
                r"inventario orbital inicial no esta disponible",
                r"camara orbital no figura como fuente primaria",
                r"inventario inicial exige una rotacion",
                r"inventario orbital.*giro.*inesperad",
            ),
            success_explanation=(
                "The initial simulation inventory was ready from the orbital "
                "camera without rotating the base."
            ),
            failure_explanation=(
                "The log says the initial orbital inventory or no-turn policy "
                "was not valid."
            ),
            unknown_explanation=(
                "No initial orbital inventory without-turn evidence was found."
            ),
        ),
        "scan_first_blocked": _boolean_check(
            lines=lines,
            success_patterns=(
                r"scan_first_blocked",
                r"PASS:.*orden.*bloquead.*antes del scan",
                r"PASS:.*bloquead.*antes del scan inicial",
            ),
            failure_patterns=(
                r"orden previa.*no fue bloqueada.*scan",
                r"Se esperaba HTTP 409",
                r"bloqueo scan-first no devolvio",
            ),
            success_explanation="The pre-scan object command was blocked by scan-first.",
            failure_explanation="The log says the pre-scan object command was not blocked correctly.",
            unknown_explanation="No scan-first blocking evidence was found.",
        ),
        "explore_environment_completed": _boolean_check(
            lines=lines,
            success_patterns=(
                r"PASS: reconocimiento inicial completo",
                r"accion=explore_environment\s+fase=completed",
                r"explore_environment.*completed",
            ),
            failure_patterns=(
                r"explore_environment no termino",
                r"orden inicial no resolvio explore_environment",
                r"gateway no ejecuto el reconocimiento inicial",
                r"Timeout.*explore_environment",
            ),
            success_explanation="explore_environment reached a completed marker.",
            failure_explanation="The log says explore_environment did not complete.",
            unknown_explanation="No explore_environment completion evidence was found.",
        ),
        "duplicate_disambiguation": _boolean_check(
            lines=lines,
            success_patterns=(
                r"PASS: el dialogo exige aclaracion ordinal",
                r"PASS:.*la segunda.*resolvio",
                r"aclaracion ordinal.*verificad",
                r"referencia ambigua.*aclar",
            ),
            failure_patterns=(
                r"referencia repetida no solicito aclaracion",
                r"Una referencia ambigua quedo lista para ejecutar",
                r"aclaracion ordinal eligio otro",
                r"seleccion ordinal no dejo",
                r"opciones de aclaracion no preservan",
            ),
            success_explanation="Duplicate-object disambiguation was observed.",
            failure_explanation="The log says duplicate-object disambiguation failed.",
            unknown_explanation="No duplicate-object disambiguation evidence was found.",
        ),
        "visual_target_navigation": _boolean_check(
            lines=lines,
            success_patterns=(
                r"PASS: accion navegable completa",
                r"find_visual_target.*completed",
                r"fases=.*navigating.*completed",
            ),
            failure_patterns=(
                r"no produjo una accion navegable",
                r"runtime rechazo la accion navegable",
                r"no atraveso una fase Nav2 navegable",
                r"find_visual_target no termino",
            ),
            success_explanation="Navigation to the exact visual target completed.",
            failure_explanation="The log says visual-target navigation failed.",
            unknown_explanation="No visual-target navigation evidence was found.",
        ),
        "final_stop_cleaned_processes": _boolean_check(
            lines=lines,
            success_patterns=(
                r"Parada limpia verificada",
                r"\[PASS\] Demo detenida",
                r"\[PASS\]\s*Smoke lab_discovery HRI completo",
            ),
            failure_patterns=(
                r"No se pudo verificar la parada limpia",
                r"sigue respondiendo tras la parada",
                r"PID registrado .* sigue vivo",
                r"stop_voice_nav2_demo\.sh no termino",
            ),
            success_explanation="The final stop reported a clean shutdown.",
            failure_explanation="The log says final cleanup did not complete cleanly.",
            unknown_explanation="No final cleanup evidence was found.",
        ),
    }

    failure_lines = [
        _shorten(line)
        for line in _matching_lines(
            lines,
            (
                r"\[FAIL\]",
                r"\bFAIL:",
                r"Traceback \(most recent call last\)",
            ),
        )
    ]
    notes = [
        "This exporter is offline and only interprets an existing smoke log.",
        "Missing markers are reported as UNKNOWN instead of failing the export.",
        "Sensitive tokens and credential-looking values are redacted from exported summaries.",
    ]

    return {
        "version": REPORT_VERSION,
        "generated_at": generated.isoformat(timespec="seconds"),
        "status": fields["smoke_result"]["status"],
        "log": {
            "path": str(log_path),
            "provided": True,
            "exists": True,
            "date": log_date,
            "date_source": date_source,
            "modified_at": modified_at,
            "read_error": "",
            "line_count": len(lines),
        },
        "fields": fields,
        "checks": checks,
        "failure_lines": failure_lines,
        "notes": notes,
    }


def _markdown_cell(value: object) -> str:
    text = "" if value is None else str(value)
    return " ".join(text.replace("|", "/").split())


def render_markdown(report: dict[str, Any]) -> str:
    fields = report["fields"]
    checks = report["checks"]

    marker_rows = [
        "| Marker | Status | Value | Evidence |",
        "|---|---|---|---|",
    ]
    for name in ("smoke_result", "scenario", "seed", "object_inventory_count"):
        item = fields[name]
        marker_rows.append(
            "| "
            + " | ".join(
                [
                    _markdown_cell(name),
                    _markdown_cell(item["status"]),
                    _markdown_cell(item["value"]),
                    _markdown_cell(item.get("evidence", "")),
                ]
            )
            + " |"
        )

    check_rows = [
        "| Check | Status | Value | Evidence | Explanation |",
        "|---|---|---|---|---|",
    ]
    for name, item in checks.items():
        check_rows.append(
            "| "
            + " | ".join(
                [
                    _markdown_cell(name),
                    _markdown_cell(item["status"]),
                    _markdown_cell(item["value"]),
                    _markdown_cell(item.get("evidence", "")),
                    _markdown_cell(item.get("explanation", "")),
                ]
            )
            + " |"
        )

    failures = report.get("failure_lines") or []
    failure_text = "\n".join(f"- `{_markdown_cell(line)}`" for line in failures)
    if not failure_text:
        failure_text = "- none"

    log = report["log"]
    notes = "\n".join(f"- {_markdown_cell(note)}" for note in report.get("notes", []))
    return f"""# lab_discovery evidence summary

Generated: `{report["generated_at"]}`

Status: `{report["status"]}`

## Source

- Smoke log: `{_markdown_cell(log.get("path"))}`
- Log exists: `{log.get("exists")}`
- Log date: `{_markdown_cell(log.get("date"))}`
- Date source: `{_markdown_cell(log.get("date_source"))}`

## Run Markers

{chr(10).join(marker_rows)}

## Evidence Checks

{chr(10).join(check_rows)}

## Failure Lines

{failure_text}

## Notes

{notes}
"""


def export_evidence(smoke_log: Path | None, output_dir: Path) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    report = parse_smoke_log(smoke_log)
    markdown = render_markdown(report)

    json_path = output_dir / "summary.json"
    markdown_path = output_dir / "summary.md"
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    markdown_path.write_text(markdown, encoding="utf-8")
    return {"json": json_path, "markdown": markdown_path}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Export an offline lab_discovery smoke evidence summary without "
            "starting ROS, Gazebo, RViz, or the runtime."
        )
    )
    parser.add_argument(
        "--smoke-log",
        type=Path,
        default=None,
        help="Optional path to a smoke-lab-discovery log.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help=(
            "Directory for summary.json and summary.md. Default: "
            "var/control_center/evidence/lab_discovery/<timestamp>/"
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    output_dir = args.output_dir or default_output_dir()
    paths = export_evidence(args.smoke_log, output_dir)
    print(f"[PASS] lab_discovery evidence JSON: {paths['json']}")
    print(f"[PASS] lab_discovery evidence Markdown: {paths['markdown']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
