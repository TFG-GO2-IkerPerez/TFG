from __future__ import annotations

import json
import subprocess
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts/prepare_faster_whisper_asr.sh"
TOOL = REPO / "tools/prepare_faster_whisper_asr.py"
ENV_EXAMPLE = REPO / ".env.example"


def test_prepare_faster_whisper_asr_dry_run_writes_local_contract(
    tmp_path: Path,
) -> None:
    target = tmp_path / "models" / "small"
    env_file = tmp_path / "faster_whisper.env"
    report = tmp_path / "report.json"

    result = subprocess.run(
        [
            str(SCRIPT),
            "--model",
            "small",
            "--target",
            str(target),
            "--env-file",
            str(env_file),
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
    assert payload["schema"] == "tfg.asr.faster_whisper_prepare.v1"
    assert payload["dry_run"] is True
    assert payload["download_executed"] is False
    assert payload["target"] == str(target.resolve())
    assert payload["target_has_model_files"] is False
    assert payload["status"]["backend"] == "faster_whisper"
    assert payload["status"]["config"]["model_is_local_path"] is True
    assert payload["status"]["config"]["model_download_allowed"] is False
    assert payload["status"]["release_ready"] is False
    assert env_file.read_text(encoding="utf-8").count("ALLOW_MODEL_DOWNLOAD=0") == 1
    assert report.is_file()


def test_prepare_faster_whisper_asr_requires_explicit_execute_for_download() -> None:
    source = TOOL.read_text(encoding="utf-8")

    assert "Dry-run by default; downloads require --execute." in source
    assert '"--execute", action="store_true", help="Download/precache model."' in source
    assert "if args.execute:" in source
    assert "snapshot_download(" in source
    assert "VOICE_GATEWAY_FASTER_WHISPER_ALLOW_MODEL_DOWNLOAD=0" in source


def test_env_example_defaults_to_safe_mock_until_local_asr_is_prepared() -> None:
    content = ENV_EXAMPLE.read_text(encoding="utf-8")

    assert "VOICE_GATEWAY_TRANSCRIBER=mock" in content
    assert "scripts/prepare_faster_whisper_asr.sh --execute" in content
    assert (
        "VOICE_GATEWAY_FASTER_WHISPER_MODEL=.deps/asr/faster-whisper/small" in content
    )
    assert "VOICE_GATEWAY_FASTER_WHISPER_ALLOW_MODEL_DOWNLOAD=0" in content
