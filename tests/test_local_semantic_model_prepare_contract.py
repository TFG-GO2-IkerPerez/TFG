from __future__ import annotations

import hashlib
import json
import os
import subprocess
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "prepare_local_semantic_model.sh"
TOOL = REPO / "tools" / "prepare_local_semantic_model.py"
START = REPO / "scripts" / "start_local_semantic_model.sh"
STOP = REPO / "scripts" / "stop_local_semantic_model.sh"
SOURCE_ACTIVE = REPO / "scripts" / "source_prepared_semantic_env.sh"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _isolated_clean_git_path(base: Path) -> str:
    """Keep contract tests deterministic while the developer worktree is dirty."""
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=REPO,
        check=True,
        text=True,
        stdout=subprocess.PIPE,
    ).stdout.strip()
    bin_dir = base / "clean-git-bin"
    bin_dir.mkdir(exist_ok=True)
    git = bin_dir / "git"
    git.write_text(
        "#!/usr/bin/env bash\n"
        'for arg in "$@"; do\n'
        '  case "$arg" in\n'
        f"    rev-parse) printf '%s\\n' '{commit}'; exit 0 ;;\n"
        "    status) exit 0 ;;\n"
        "  esac\n"
        "done\n"
        'exec /usr/bin/git "$@"\n',
        encoding="utf-8",
    )
    git.chmod(0o755)
    return f"{bin_dir}:{os.environ.get('PATH', '')}"


def _source_active_contract(
    env_file: Path, report: Path
) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment.update(
        {
            "REPO_ROOT": str(REPO),
            "TFG_PREPARED_SEMANTIC_ENV": str(env_file),
            "TFG_SEMANTIC_PROMOTION_REPORT": str(report),
            "PATH": _isolated_clean_git_path(env_file.parent),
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


def _source_active_state(
    *,
    env_file: Path | None = None,
    report: Path | None = None,
    initial: dict[str, str] | None = None,
    repo_root: Path = REPO,
) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    for name in (
        "TFG_PREPARED_SEMANTIC_ENV",
        "TFG_SEMANTIC_PROMOTION_REPORT",
        "TFG_SEMANTIC_BACKEND",
        "VOICE_GATEWAY_SEMANTIC_INTERPRETER_BACKEND",
    ):
        environment.pop(name, None)
    environment.update(
        {
            "REPO_ROOT": str(repo_root),
            "SOURCE_ACTIVE": str(SOURCE_ACTIVE),
            **(initial or {}),
        }
    )
    if repo_root == REPO:
        environment["PATH"] = _isolated_clean_git_path(
            (env_file or report or repo_root).parent
        )
    if env_file is not None:
        environment["TFG_PREPARED_SEMANTIC_ENV"] = str(env_file)
    if report is not None:
        environment["TFG_SEMANTIC_PROMOTION_REPORT"] = str(report)
    return subprocess.run(
        [
            "bash",
            "-c",
            'repo_root="$REPO_ROOT"; source "$SOURCE_ACTIVE"; '
            'printf "%s|%s|%s|%s|%s|%s|%s" '
            '"${TFG_SEMANTIC_BACKEND:-unset}" '
            '"${VOICE_GATEWAY_SEMANTIC_INTERPRETER_BACKEND:-unset}" '
            '"${VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_MODEL:-unset}" '
            '"${VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_ENDPOINT:-unset}" '
            '"${TFG_SEMANTIC_LOCAL_AUTOSTART:-unset}" '
            '"${TFG_SEMANTIC_RELEASE_TIER:-unset}" '
            '"${TFG_SEMANTIC_STRICT_PROMOTION:-unset}"',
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
                "VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_FORMAT=ollama_chat",
                "VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_KEEP_ALIVE=30m",
                "VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_FIRST_BEFORE_CLOUD=1",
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
        artifact_payload = {"artifact": field}
        if field == "registration_report":
            artifact_payload["endpoint"] = report["endpoint"]
        artifact.write_text(json.dumps(artifact_payload), encoding="utf-8")
        report[field] = str(artifact)
        report[f"{field}_sha256"] = _sha256(artifact)
    report_path = tmp_path / "model_promotion.json"
    report_path.write_text(json.dumps(report), encoding="utf-8")
    return env_file, report_path, report


def _write_guarded_contract(
    tmp_path: Path,
) -> tuple[Path, Path, dict[str, object], dict[str, object]]:
    env_file, report_path, report = _write_promoted_contract(tmp_path)
    env_file.write_text(
        env_file.read_text(encoding="utf-8").replace(
            "TFG_SEMANTIC_BACKEND=cloud",
            "TFG_SEMANTIC_BACKEND=local_model",
            1,
        )
        + "TFG_SEMANTIC_RELEASE_TIER=guarded_operational\n"
        + "TFG_SEMANTIC_STRICT_PROMOTION=0\n",
        encoding="utf-8",
    )
    current_commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=REPO,
        check=True,
        text=True,
        stdout=subprocess.PIPE,
    ).stdout.strip()
    generated_at = datetime.now(timezone.utc).isoformat()
    regression_dataset = tmp_path / "regression_dataset.json"
    regression_dataset.write_text("{}", encoding="utf-8")
    inputs: dict[str, dict[str, str]] = {}
    for key in ("schema", "context", "contexts"):
        artifact = tmp_path / f"{key}.json"
        artifact.write_text(json.dumps({"artifact": key}), encoding="utf-8")
        inputs[key] = {"path": str(artifact), "sha256": _sha256(artifact)}
    benchmark_tool = REPO / "tools" / "benchmark_semantic_interpreters.py"
    inputs["benchmark_tool"] = {
        "path": str(benchmark_tool),
        "sha256": _sha256(benchmark_tool),
    }
    inputs["dataset"] = {
        "path": str(regression_dataset),
        "sha256": _sha256(regression_dataset),
    }
    boundary = {
        "may_publish_ros": False,
        "may_call_task_manager": False,
        "may_generate_motion_command": False,
        "must_pass_graph_validation": True,
        "must_pass_safety_supervisor": True,
    }
    activation_evidence: dict[str, object] = {
        "schema": "tfg.semantic-interpreter.guarded-activation-evidence.v1",
        "generated_at": generated_at,
        "source_git": {"commit": current_commit, "dirty": False},
        "model": report["model"],
        "ollama_model_id": "sha256:accepted",
        "model_sha256": "a" * 64,
        "endpoint": report["endpoint"],
        "registration_report": {
            "path": report["registration_report"],
            "sha256": report["registration_report_sha256"],
        },
        "inputs": inputs,
        "measured_payload_digest_algorithm": "sha256-canonical-json-v1",
        "measured_payload_sha256": hashlib.sha256(b"{}").hexdigest(),
        "execution_boundary": boundary,
    }
    regression_report = tmp_path / "regression_report.json"
    regression: dict[str, object] = {"activation_evidence": activation_evidence}
    regression_report.write_text(json.dumps(regression), encoding="utf-8")
    regression_manifest = tmp_path / "regression_manifest.json"
    regression_manifest.write_text("{}", encoding="utf-8")
    report.update(
        {
            "schema": "tfg.semantic-model-operational-activation.v1",
            "activation_tier": "guarded_operational",
            "strict_promotion_passed": False,
            "ollama_model_id": "sha256:accepted",
            "gguf_sha256": "a" * 64,
            "activation_git": {"commit": current_commit, "dirty": False},
            "execution_boundary": boundary,
            "regression_manifest": str(regression_manifest),
            "regression_manifest_sha256": _sha256(regression_manifest),
            "regression_dataset": str(regression_dataset),
            "regression_dataset_sha256": _sha256(regression_dataset),
            "regression_report": str(regression_report),
            "regression_report_sha256": _sha256(regression_report),
            "benchmark_evidence": {
                "generated_at": generated_at,
                "source_git": activation_evidence["source_git"],
                "inputs": inputs,
                "endpoint": report["endpoint"],
                "measured_payload_sha256": activation_evidence[
                    "measured_payload_sha256"
                ],
            },
        }
    )
    report_path.write_text(json.dumps(report), encoding="utf-8")
    return env_file, report_path, report, regression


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


def test_local_semantic_start_serializes_indefinite_keep_alive_as_number(
    tmp_path: Path,
) -> None:
    received: list[dict[str, object]] = []

    class OllamaStub(BaseHTTPRequestHandler):
        def log_message(self, _format: str, *args: object) -> None:
            return

        def _reply(self, payload: dict[str, object]) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:  # noqa: N802 - stdlib callback name
            length = int(self.headers.get("Content-Length", "0"))
            received.append(json.loads(self.rfile.read(length).decode("utf-8")))
            self._reply({"message": {"content": '{"ready": true}'}})

        def do_GET(self) -> None:  # noqa: N802 - stdlib callback name
            self._reply({"models": [{"name": "tfg-semantic-accepted:latest"}]})

    server = ThreadingHTTPServer(("127.0.0.1", 0), OllamaStub)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env_file, report_path, report = _write_promoted_contract(tmp_path)
        endpoint = f"http://127.0.0.1:{server.server_port}/api/chat"
        env_file.write_text(
            env_file.read_text(encoding="utf-8").replace(
                "http://127.0.0.1:11434/api/chat", endpoint
            ),
            encoding="utf-8",
        )
        report["endpoint"] = endpoint
        report_path.write_text(json.dumps(report), encoding="utf-8")
        runtime_report = tmp_path / "runtime.json"
        environment = os.environ.copy()
        environment.update(
            {
                "TFG_PREPARED_SEMANTIC_ENV": str(env_file),
                "TFG_SEMANTIC_PROMOTION_REPORT": str(report_path),
                "TFG_SEMANTIC_RUNTIME_KEEP_ALIVE": "-1",
                "TFG_SEMANTIC_LOCAL_RUNTIME_REPORT": str(runtime_report),
                "PATH": _isolated_clean_git_path(tmp_path),
            }
        )

        result = subprocess.run(
            [str(START), "--quiet"],
            cwd=REPO,
            env=environment,
            check=False,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2.0)

    assert result.returncode == 0, result.stderr
    assert received and received[0]["keep_alive"] == -1
    assert type(received[0]["keep_alive"]) is int
    assert json.loads(runtime_report.read_text(encoding="utf-8"))["keep_alive"] == -1


def test_active_semantic_env_requires_promotion_evidence(tmp_path: Path) -> None:
    env_file, _, _ = _write_promoted_contract(tmp_path)

    result = _source_active_state(
        env_file=env_file,
        report=tmp_path / "missing-promotion.json",
        initial={
            "TFG_SEMANTIC_BACKEND": "cloud",
            "VOICE_GATEWAY_SEMANTIC_INTERPRETER_BACKEND": "cloud_gemini",
            "VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_MODEL": "stale-model",
            "VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_ENDPOINT": "http://127.0.0.1:9999/api/chat",
            "TFG_SEMANTIC_LOCAL_AUTOSTART": "1",
        },
    )

    assert result.stdout == "cloud_gemini|cloud_gemini|unset|unset|0|unpromoted|0"
    assert "falta promocion valida" in result.stderr


def test_active_semantic_env_sources_exact_promoted_contract(tmp_path: Path) -> None:
    env_file, report_path, _ = _write_promoted_contract(tmp_path)

    result = _source_active_contract(env_file, report_path)

    assert result.stdout == "tfg-semantic-accepted"
    assert result.stderr == ""


def test_active_semantic_env_keeps_model_resident_for_runtime(
    tmp_path: Path,
) -> None:
    env_file, report_path, _ = _write_promoted_contract(tmp_path)
    environment = os.environ.copy()
    environment.update(
        {
            "REPO_ROOT": str(REPO),
            "TFG_PREPARED_SEMANTIC_ENV": str(env_file),
            "TFG_SEMANTIC_PROMOTION_REPORT": str(report_path),
            "PATH": _isolated_clean_git_path(tmp_path),
        }
    )

    result = subprocess.run(
        [
            "bash",
            "-c",
            'repo_root="$REPO_ROOT"; '
            'source "$REPO_ROOT/scripts/source_prepared_semantic_env.sh"; '
            'printf "%s" "$VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_KEEP_ALIVE"',
        ],
        cwd=REPO,
        env=environment,
        check=True,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    assert result.stdout == "-1"
    assert result.stderr == ""


def test_active_semantic_env_rejects_tampered_release_artifact(tmp_path: Path) -> None:
    env_file, report_path, report = _write_promoted_contract(tmp_path)
    Path(str(report["matrix"])).write_text("tampered", encoding="utf-8")

    result = _source_active_state(
        env_file=env_file,
        report=report_path,
        initial={
            "TFG_SEMANTIC_BACKEND": "cloud",
            "VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_MODEL": "stale-model",
        },
    )

    assert result.stdout == "cloud|cloud|unset|unset|0|unpromoted|0"
    assert "falta promocion valida" in result.stderr


def test_active_semantic_env_accepts_explicit_guarded_operational_tier(
    tmp_path: Path,
) -> None:
    env_file, report_path, _, _ = _write_guarded_contract(tmp_path)

    result = _source_active_contract(env_file, report_path)

    assert result.stdout == "tfg-semantic-accepted"
    assert result.stderr == ""


def test_guarded_contract_defaults_local_and_cloud_requires_explicit_opt_in(
    tmp_path: Path,
) -> None:
    env_file, report_path, _, _ = _write_guarded_contract(tmp_path)

    local = _source_active_state(env_file=env_file, report=report_path)
    cloud = _source_active_state(
        env_file=env_file,
        report=report_path,
        initial={"TFG_SEMANTIC_BACKEND": "cloud"},
    )

    assert local.stdout.startswith("local_model|local_model|")
    assert cloud.stdout.startswith("cloud|cloud|")


def test_active_semantic_env_keeps_compatible_model_with_dirty_worktree(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(
        ["git", "config", "user.email", "test@example.invalid"],
        cwd=repo,
        check=True,
    )
    subprocess.run(["git", "config", "user.name", "TFG Test"], cwd=repo, check=True)
    tracked = repo / "tracked.txt"
    tracked.write_text("clean\n", encoding="utf-8")
    subprocess.run(["git", "add", "tracked.txt"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "fixture"], cwd=repo, check=True)
    tracked.write_text("dirty\n", encoding="utf-8")
    env_file, report, _, _ = _write_guarded_contract(tmp_path)

    result = _source_active_state(
        env_file=env_file,
        report=report,
        repo_root=repo,
    )

    assert result.stdout.startswith(
        "local_model|local_model|tfg-semantic-accepted|http://127.0.0.1:11434/api/chat|1|guarded_operational|0"
    )
    assert result.stderr == ""


def test_active_semantic_env_keeps_compatible_model_after_evidence_ages(
    tmp_path: Path,
) -> None:
    env_file, report_path, report, regression = _write_guarded_contract(tmp_path)
    stale_time = "2025-01-01T00:00:00+00:00"
    activation_evidence = regression["activation_evidence"]
    assert isinstance(activation_evidence, dict)
    activation_evidence["generated_at"] = stale_time
    regression_path = Path(str(report["regression_report"]))
    regression_path.write_text(json.dumps(regression), encoding="utf-8")
    report["regression_report_sha256"] = _sha256(regression_path)
    benchmark_evidence = report["benchmark_evidence"]
    assert isinstance(benchmark_evidence, dict)
    benchmark_evidence["generated_at"] = stale_time
    report_path.write_text(json.dumps(report), encoding="utf-8")

    result = _source_active_state(env_file=env_file, report=report_path)

    assert result.stdout.startswith("local_model|local_model|tfg-semantic-accepted|")
    assert result.stderr == ""


def test_active_semantic_env_rejects_tampered_activation_provenance(
    tmp_path: Path,
) -> None:
    env_file, report_path, report, _ = _write_guarded_contract(tmp_path)
    activation_git = report["activation_git"]
    assert isinstance(activation_git, dict)
    activation_git["commit"] = "0" * 40
    report_path.write_text(json.dumps(report), encoding="utf-8")

    result = _source_active_state(env_file=env_file, report=report_path)

    assert result.stdout == "rules|rules|unset|unset|0|unpromoted|0"
    assert "falta promocion valida" in result.stderr


def test_active_semantic_env_preserves_direct_cloud_without_local_contract(
    tmp_path: Path,
) -> None:
    result = _source_active_state(
        initial={
            "TFG_SEMANTIC_BACKEND": "cloud",
            "VOICE_GATEWAY_SEMANTIC_INTERPRETER_BACKEND": "cloud_gemini",
            "VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_MODEL": "stale-model",
            "VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_ENDPOINT": "http://127.0.0.1:9999/api/chat",
        },
        repo_root=tmp_path,
    )

    assert result.stdout == "cloud_gemini|cloud_gemini|unset|unset|0|unpromoted|0"
    assert result.stderr == ""


def test_active_semantic_env_missing_contract_preserves_tfg_cloud_fallback(
    tmp_path: Path,
) -> None:
    result = _source_active_state(
        initial={
            "TFG_SEMANTIC_BACKEND": "cloud",
            "VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_MODEL": "stale-model",
            "VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_FORMAT": "ollama_chat",
            "VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_KEEP_ALIVE": "30m",
            "VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_FIRST_BEFORE_CLOUD": "1",
        },
        repo_root=tmp_path,
    )

    assert result.stdout == "cloud|cloud|unset|unset|0|unpromoted|0"
    assert result.stderr == ""


def test_active_semantic_env_rejects_changed_semantic_input_but_keeps_cloud(
    tmp_path: Path,
) -> None:
    env_file, report_path, report, _ = _write_guarded_contract(tmp_path)
    benchmark_evidence = report["benchmark_evidence"]
    assert isinstance(benchmark_evidence, dict)
    inputs = benchmark_evidence["inputs"]
    assert isinstance(inputs, dict)
    schema = inputs["schema"]
    assert isinstance(schema, dict)
    Path(str(schema["path"])).write_text("changed", encoding="utf-8")

    result = _source_active_state(
        env_file=env_file,
        report=report_path,
        initial={"TFG_SEMANTIC_BACKEND": "cloud"},
    )

    assert result.stdout == "cloud|cloud|unset|unset|0|unpromoted|0"
    assert "falta promocion valida" in result.stderr


def test_guarded_benchmark_checks_clean_git_before_python_and_skips_dotenv() -> None:
    source = (REPO / "scripts" / "benchmark_semantic_interpreters.sh").read_text(
        encoding="utf-8"
    )

    git_preflight = source.index("status --porcelain --untracked-files=all")
    python_preflight = source.index("--preflight-only")
    assert git_preflight < python_preflight
    assert '"$guarded_activation" == "0" && -f "$repo_root/.env"' in source


def test_guarded_benchmark_fails_closed_before_python_when_git_status_fails(
    tmp_path: Path,
) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    marker = tmp_path / "python-invoked"
    git = bin_dir / "git"
    git.write_text("#!/usr/bin/env bash\nexit 9\n", encoding="utf-8")
    git.chmod(0o755)
    python = bin_dir / "python"
    python.write_text(
        f"#!/usr/bin/env bash\nprintf invoked > {marker!s}\n",
        encoding="utf-8",
    )
    python.chmod(0o755)
    environment = os.environ.copy()
    environment.update(
        {
            "PATH": f"{bin_dir}:{environment.get('PATH', '')}",
            "PYTHON": str(python),
        }
    )

    result = subprocess.run(
        [
            str(REPO / "scripts" / "benchmark_semantic_interpreters.sh"),
            "--live-models",
            "--guarded-activation-evidence",
        ],
        cwd=REPO,
        env=environment,
        check=False,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    assert result.returncode == 2
    assert "No se pudo comprobar el estado Git" in result.stderr
    assert not marker.exists()
