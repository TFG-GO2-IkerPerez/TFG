from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "prepare_local_semantic_model.sh"
TOOL = REPO / "tools" / "prepare_local_semantic_model.py"
START = REPO / "scripts" / "start_local_semantic_model.sh"
STOP = REPO / "scripts" / "stop_local_semantic_model.sh"
SOURCE_ACTIVE = REPO / "scripts" / "source_prepared_semantic_env.sh"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _source_active_contract(
    env_file: Path, report: Path
) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment.update(
        {
            "REPO_ROOT": str(REPO),
            "TFG_PREPARED_SEMANTIC_ENV": str(env_file),
            "TFG_SEMANTIC_PROMOTION_REPORT": str(report),
        }
    )
    return subprocess.run(
        [
            "bash",
            "-c",
            'repo_root="$REPO_ROOT"; source "$REPO_ROOT/scripts/source_prepared_semantic_env.sh"; '
            'printf "%s" "${VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_MODEL:-unset}"',
        ],
        cwd=REPO,
        env=environment,
        check=True,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def _write_promoted_contract(tmp_path: Path) -> tuple[Path, Path, dict[str, object]]:
    env_file = tmp_path / "local_model.env"
    env_file.write_text(
        "\n".join(
            (
                "TFG_SEMANTIC_BACKEND=cloud",
                "VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_ENDPOINT=http://127.0.0.1:11434/api/chat",
                "VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_MODEL=tfg-semantic-accepted",
                "TFG_SEMANTIC_LOCAL_AUTOSTART=1",
                "",
            )
        ),
        encoding="utf-8",
    )
    report: dict[str, object] = {
        "schema": "tfg.semantic-model-promotion.v1",
        "ok": True,
        "executed": True,
        "model": "tfg-semantic-accepted",
        "endpoint": "http://127.0.0.1:11434/api/chat",
        "env_file": str(env_file),
        "execution_boundary": {
            "may_publish_ros": False,
            "may_call_task_manager": False,
            "may_generate_motion_command": False,
        },
    }
    for field in (
        "matrix",
        "training_manifest",
        "registration_report",
        "corpus_manifest",
    ):
        artifact = tmp_path / f"{field}.json"
        artifact.write_text(json.dumps({"artifact": field}), encoding="utf-8")
        report[field] = str(artifact)
        report[f"{field}_sha256"] = _sha256(artifact)
    report_path = tmp_path / "model_promotion.json"
    report_path.write_text(json.dumps(report), encoding="utf-8")
    return env_file, report_path, report


def test_prepare_local_semantic_model_dry_run_writes_loopback_contract(
    tmp_path: Path,
) -> None:
    target = tmp_path / "models" / "semantic"
    env_file = tmp_path / "semantic.env"
    modelfile = tmp_path / "Modelfile"
    report = tmp_path / "report.json"

    result = subprocess.run(
        [
            str(SCRIPT),
            "--target",
            str(target),
            "--env-file",
            str(env_file),
            "--modelfile",
            str(modelfile),
            "--report",
            str(report),
            "--json",
        ],
        cwd=REPO,
        check=True,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    payload = json.loads(result.stdout)
    assert payload["schema"] == "tfg.semantic_local_model_prepare.v2"
    assert payload["ok"] is True
    assert payload["dry_run"] is True
    assert payload["download_executed"] is False
    assert payload["registration_executed"] is False
    assert payload["warmup_executed"] is False
    assert payload["model_ready"] is False
    assert payload["endpoint"] == "http://127.0.0.1:11434/api/chat"
    assert payload["execution_boundary"]["may_publish_ros"] is False
    assert payload["runtime_activated"] is False
    assert (
        payload["execution_boundary"]["network_download_during_gateway_request"]
        is False
    )
    assert "LOCAL_ENDPOINT=http://127.0.0.1:11434/api/chat" in env_file.read_text(
        encoding="utf-8"
    )
    assert "LOCAL_FORMAT=ollama_chat" in env_file.read_text(encoding="utf-8")
    assert "Candidate-only contract" in env_file.read_text(encoding="utf-8")
    modelfile_text = modelfile.read_text(encoding="utf-8")
    assert "PARAMETER num_ctx 2048" in modelfile_text
    assert "PARAMETER temperature 0" in modelfile_text
    assert "PARAMETER seed 42" in modelfile_text
    assert report.is_file()


def test_prepare_local_semantic_model_requires_explicit_prepare_steps() -> None:
    source = TOOL.read_text(encoding="utf-8")

    assert "download requires --execute" in source
    assert '"--execute"' in source
    assert '"--register"' in source
    assert '"--warmup"' in source
    assert "hf_hub_download(" in source
    assert "DEFAULT_REVISION" in source
    assert "network_download_during_gateway_request" in source
    assert "scripts/promote_semantic_model.sh" in source
    assert "nvidia-smi --gpu-reset" not in source


def test_prepare_cannot_overwrite_active_runtime_contract(tmp_path: Path) -> None:
    result = subprocess.run(
        [
            str(SCRIPT),
            "--target",
            str(tmp_path / "model"),
            "--env-file",
            str(REPO / "var" / "semantic" / "local_model.env"),
            "--modelfile",
            str(tmp_path / "Modelfile"),
            "--report",
            str(tmp_path / "report.json"),
            "--json",
        ],
        cwd=REPO,
        check=False,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    assert result.returncode == 2
    payload = json.loads(result.stdout)
    assert payload["ok"] is False
    assert "promote_semantic_model.sh" in payload["error"]


def test_local_semantic_start_stop_are_loopback_and_non_destructive() -> None:
    start = START.read_text(encoding="utf-8")
    stop = STOP.read_text(encoding="utf-8")

    assert "/api/ps" in start
    assert "127.0.0.1" in start
    assert '"think": False' in start
    assert 'if ":" in configured_name' in start
    assert "may_publish_ros" in start
    assert "ollama stop" in stop
    assert "gpu-reset" not in start + stop


def test_active_semantic_env_requires_promotion_evidence(tmp_path: Path) -> None:
    env_file, _, _ = _write_promoted_contract(tmp_path)

    result = _source_active_contract(env_file, tmp_path / "missing-promotion.json")

    assert result.stdout == "unset"
    assert "falta promocion valida" in result.stderr


def test_active_semantic_env_sources_exact_promoted_contract(tmp_path: Path) -> None:
    env_file, report_path, _ = _write_promoted_contract(tmp_path)

    result = _source_active_contract(env_file, report_path)

    assert result.stdout == "tfg-semantic-accepted"
    assert result.stderr == ""


def test_active_semantic_env_rejects_tampered_release_artifact(tmp_path: Path) -> None:
    env_file, report_path, report = _write_promoted_contract(tmp_path)
    Path(str(report["matrix"])).write_text("tampered", encoding="utf-8")

    result = _source_active_contract(env_file, report_path)

    assert result.stdout == "unset"
    assert "falta promocion valida" in result.stderr


def test_active_semantic_env_accepts_explicit_guarded_operational_tier(
    tmp_path: Path,
) -> None:
    env_file, report_path, report = _write_promoted_contract(tmp_path)
    env_file.write_text(
        env_file.read_text(encoding="utf-8")
        + "TFG_SEMANTIC_RELEASE_TIER=guarded_operational\n"
        + "TFG_SEMANTIC_STRICT_PROMOTION=0\n",
        encoding="utf-8",
    )
    report["schema"] = "tfg.semantic-model-operational-activation.v1"
    report["activation_tier"] = "guarded_operational"
    report["strict_promotion_passed"] = False
    report["execution_boundary"].update(
        {
            "must_pass_graph_validation": True,
            "must_pass_safety_supervisor": True,
        }
    )
    for field in ("regression_manifest", "regression_dataset", "regression_report"):
        artifact = tmp_path / f"{field}.json"
        artifact.write_text(json.dumps({"artifact": field}), encoding="utf-8")
        report[field] = str(artifact)
        report[f"{field}_sha256"] = _sha256(artifact)
    report_path.write_text(json.dumps(report), encoding="utf-8")

    result = _source_active_contract(env_file, report_path)

    assert result.stdout == "tfg-semantic-accepted"
    assert result.stderr == ""
