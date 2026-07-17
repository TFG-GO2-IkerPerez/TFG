from __future__ import annotations

import json
from pathlib import Path

from export_lab_discovery_evidence import export_evidence, parse_smoke_log


def _load_summary(path: Path) -> dict[str, object]:
    return json.loads(path.read_text(encoding="utf-8"))


def test_lab_discovery_evidence_export_pass_complete(tmp_path: Path) -> None:
    log_path = tmp_path / "smoke-lab-discovery-pass.log"
    log_path.write_text(
        "\n".join(
            [
                "[TFG] Smoke lab_discovery HRI",
                "[TFG] Semilla=42 objetos=8 timeout_arranque=1200s",
                "[TFG] [1/7] Lanzando lab_discovery con voz mock",
                "[TFG] PASS: inventario orbital inicial listo sin giro de la base; detecciones=8.",
                "[TFG] PASS: 'mira que hay' devuelve un resumen natural del inventario orbital.",
                "[TFG] accion=explore_environment fase=completed mensaje=done",
                "[TFG] PASS: reconocimiento inicial completo; se habilitan ordenes HRI.",
                "[TFG] PASS: inventario repetido verificado: ball_01, ball_02; la segunda debe ser ball_02.",
                "[TFG] PASS: el dialogo exige aclaracion ordinal para objetos repetidos.",
                "[TFG] PASS: 'la segunda' resolvio object_id=ball_02.",
                "[TFG] PASS: accion navegable completa con object_id exacto; fases=queued -> navigating -> completed",
                "[TFG] Parada limpia verificada.",
                "[TFG] [PASS] Smoke lab_discovery HRI completo.",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    output_dir = tmp_path / "evidence"

    paths = export_evidence(log_path, output_dir)

    assert paths["json"].name == "summary.json"
    assert paths["markdown"].name == "summary.md"
    payload = _load_summary(paths["json"])
    markdown = paths["markdown"].read_text(encoding="utf-8")

    assert payload["status"] == "PASS"
    assert payload["fields"]["scenario"]["value"] == "lab_discovery"  # type: ignore[index]
    assert payload["fields"]["seed"]["value"] == 42  # type: ignore[index]
    assert payload["fields"]["object_inventory_count"]["value"] == 8  # type: ignore[index]
    assert payload["checks"]["orbital_inventory_ready_without_turn"]["status"] == "PASS"  # type: ignore[index]
    assert payload["checks"]["explore_environment_completed"]["status"] == "PASS"  # type: ignore[index]
    assert payload["checks"]["duplicate_disambiguation"]["status"] == "PASS"  # type: ignore[index]
    assert payload["checks"]["visual_target_navigation"]["status"] == "PASS"  # type: ignore[index]
    assert payload["checks"]["final_stop_cleaned_processes"]["status"] == "PASS"  # type: ignore[index]
    assert "## Evidence Checks" in markdown


def test_lab_discovery_evidence_export_fail_partial(tmp_path: Path) -> None:
    log_path = tmp_path / "smoke-lab-discovery-fail.log"
    log_path.write_text(
        "\n".join(
            [
                "[TFG] Smoke lab_discovery HRI",
                "[TFG] Semilla=7 objetos=4",
                "[FAIL] El inventario orbital inicial no esta disponible",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    output_dir = tmp_path / "evidence"

    paths = export_evidence(log_path, output_dir)

    payload = _load_summary(paths["json"])
    assert payload["status"] == "FAIL"
    assert payload["fields"]["seed"]["value"] == 7  # type: ignore[index]
    assert payload["checks"]["orbital_inventory_ready_without_turn"]["status"] == "FAIL"  # type: ignore[index]
    assert payload["checks"]["explore_environment_completed"]["status"] == "UNKNOWN"  # type: ignore[index]
    assert payload["failure_lines"] == [
        "[FAIL] El inventario orbital inicial no esta disponible"
    ]


def test_lab_discovery_evidence_export_missing_or_absent_log(tmp_path: Path) -> None:
    absent_report = parse_smoke_log(None)
    missing_log = tmp_path / "does-not-exist.log"
    output_dir = tmp_path / "evidence"

    paths = export_evidence(missing_log, output_dir)

    missing_payload = _load_summary(paths["json"])
    assert absent_report["status"] == "UNKNOWN"
    assert absent_report["log"]["provided"] is False  # type: ignore[index]
    assert missing_payload["status"] == "UNKNOWN"
    assert missing_payload["log"]["provided"] is True  # type: ignore[index]
    assert missing_payload["log"]["exists"] is False  # type: ignore[index]
    assert (
        missing_payload["checks"]["orbital_inventory_ready_without_turn"]["status"]
        == "UNKNOWN"
    )  # type: ignore[index]


def test_lab_discovery_evidence_export_redacts_sensitive_values(tmp_path: Path) -> None:
    log_path = tmp_path / "smoke-with-secret.log"
    openai_key_name = "OPENAI" + "_API_KEY"
    gemini_key_name = "GEMINI" + "_API_KEY"
    openai_secret = "sk-" + "proj-secretvalue1234567890"
    gemini_secret = "AIza" + "SyVerySecretValue1234567890"
    log_path.write_text(
        "\n".join(
            [
                "[TFG] Smoke lab_discovery HRI",
                f"[TFG] Semilla=42 objetos=8 {openai_key_name}={openai_secret}",
                f"[FAIL] {gemini_key_name}={gemini_secret} no debe salir",
                "[TFG] [PASS] Smoke lab_discovery HRI completo.",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    output_dir = tmp_path / "evidence"

    paths = export_evidence(log_path, output_dir)

    payload_text = paths["json"].read_text(encoding="utf-8")
    markdown = paths["markdown"].read_text(encoding="utf-8")
    assert openai_secret not in payload_text
    assert gemini_secret not in payload_text
    assert openai_secret not in markdown
    assert gemini_secret not in markdown
    assert f"{openai_key_name}=[REDACTED]" in payload_text
    assert f"{gemini_key_name}=[REDACTED]" in payload_text
