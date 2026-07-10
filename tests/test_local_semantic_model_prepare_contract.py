from __future__ import annotations

import json
import subprocess
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "prepare_local_semantic_model.sh"
TOOL = REPO / "tools" / "prepare_local_semantic_model.py"
START = REPO / "scripts" / "start_local_semantic_model.sh"
STOP = REPO / "scripts" / "stop_local_semantic_model.sh"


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
