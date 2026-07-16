#!/usr/bin/env bash

# Source only a local semantic contract accepted by the release gate.
prepared_semantic_env="${TFG_PREPARED_SEMANTIC_ENV:-${repo_root:?repo_root is required}/var/semantic/local_model.env}"
semantic_promotion_report="${TFG_SEMANTIC_PROMOTION_REPORT:-${repo_root}/var/semantic/model_promotion.json}"

semantic_explicit_cloud_backend="${VOICE_GATEWAY_SEMANTIC_INTERPRETER_BACKEND:-}"
semantic_guarded_cloud_backend="$semantic_explicit_cloud_backend"
semantic_guarded_cloud_mode=0
case "${semantic_explicit_cloud_backend,,}" in
  cloud|gemini|cloud_gemini|api_model)
    semantic_explicit_cloud_mode=1
    semantic_guarded_cloud_mode=1
    ;;
  *)
    semantic_explicit_cloud_mode=0
    ;;
esac
if [[ "$semantic_guarded_cloud_mode" == "0" ]]; then
  case "${TFG_SEMANTIC_BACKEND:-}" in
    cloud|gemini|cloud_gemini|api_model)
      semantic_guarded_cloud_backend="${TFG_SEMANTIC_BACKEND}"
      semantic_guarded_cloud_mode=1
      ;;
  esac
fi

clear_prepared_semantic_env() {
  unset VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_ENDPOINT
  unset VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_MODEL
  unset VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_FORMAT
  unset VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_KEEP_ALIVE
  unset VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_FIRST_BEFORE_CLOUD
  export TFG_SEMANTIC_LOCAL_AUTOSTART=0
  export TFG_SEMANTIC_RELEASE_TIER=unpromoted
  export TFG_SEMANTIC_STRICT_PROMOTION=0
}

force_rules_semantic_backend() {
  clear_prepared_semantic_env
  export TFG_SEMANTIC_BACKEND=rules
  export VOICE_GATEWAY_SEMANTIC_INTERPRETER_BACKEND=rules
}

# Clear stale .env/local-shell values before deciding whether any optional model
# is eligible. A rejected contract must never fall through to cloud implicitly.
force_rules_semantic_backend

# Guarded activation benchmarks construct an isolated local-only interpreter
# from the validated registration report. They must not inherit either a stale
# active contract or an explicit cloud backend from the runtime shell.
if [[ "${TFG_SEMANTIC_ACTIVATION_BENCHMARK:-0}" =~ ^(1|true|yes)$ ]]; then
  return 0 2>/dev/null || exit 0
fi

semantic_contract_candidate=0
if [[ -f "$prepared_semantic_env" || -e "$semantic_promotion_report" || -n "${TFG_PREPARED_SEMANTIC_ENV+x}" || -n "${TFG_SEMANTIC_PROMOTION_REPORT+x}" ]]; then
  semantic_contract_candidate=1
fi

semantic_git_clean=0
if semantic_git_status="$(
  git -C "$repo_root" status --porcelain --untracked-files=all 2>/dev/null
)" && [[ -z "$semantic_git_status" ]]; then
  semantic_git_clean=1
fi

if [[ -f "$prepared_semantic_env" && "$semantic_git_clean" == "1" ]]; then
  semantic_contract_python="${PYTHON:-python3}"
  if "$semantic_contract_python" - "$prepared_semantic_env" "$semantic_promotion_report" "$repo_root" <<'PY'
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


env_path = Path(sys.argv[1]).expanduser().resolve()
report_path = Path(sys.argv[2]).expanduser().resolve()
repo_root = Path(sys.argv[3]).expanduser().resolve()
try:
    report = json.loads(report_path.read_text(encoding="utf-8"))
except (OSError, UnicodeError, json.JSONDecodeError):
    raise SystemExit(1)

if not isinstance(report, dict):
    raise SystemExit(1)
report_schema = report.get("schema")
strict_schema = "tfg.semantic-model-promotion.v1"
operational_schema = "tfg.semantic-model-operational-activation.v1"
if report_schema not in {strict_schema, operational_schema}:
    raise SystemExit(1)
if report.get("ok") is not True or report.get("executed") is not True:
    raise SystemExit(1)

try:
    recorded_env = Path(str(report["env_file"])).expanduser().resolve()
except (KeyError, OSError, RuntimeError, ValueError):
    raise SystemExit(1)
if recorded_env != env_path:
    raise SystemExit(1)

values: dict[str, str] = {}
try:
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()
except (OSError, UnicodeError):
    raise SystemExit(1)

model = values.get("VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_MODEL", "")
endpoint = values.get("VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_ENDPOINT", "")
if not model or report.get("model") != model:
    raise SystemExit(1)
if not endpoint or report.get("endpoint") != endpoint:
    raise SystemExit(1)
if values.get("TFG_SEMANTIC_LOCAL_AUTOSTART") != "1":
    raise SystemExit(1)
if report_schema == strict_schema:
    if values.get("TFG_SEMANTIC_RELEASE_TIER", "strict_holdout") != "strict_holdout":
        raise SystemExit(1)
    if values.get("TFG_SEMANTIC_STRICT_PROMOTION", "1") != "1":
        raise SystemExit(1)
else:
    if report.get("activation_tier") != "guarded_operational":
        raise SystemExit(1)
    if report.get("strict_promotion_passed") is not False:
        raise SystemExit(1)
    if values.get("TFG_SEMANTIC_RELEASE_TIER") != "guarded_operational":
        raise SystemExit(1)
    if values.get("TFG_SEMANTIC_STRICT_PROMOTION") != "0":
        raise SystemExit(1)

boundary = report.get("execution_boundary") or {}
if any(
    boundary.get(key) is not False
    for key in ("may_publish_ros", "may_call_task_manager", "may_generate_motion_command")
):
    raise SystemExit(1)
if report_schema == operational_schema and any(
    boundary.get(key) is not True
    for key in ("must_pass_graph_validation", "must_pass_safety_supervisor")
):
    raise SystemExit(1)

artifact_fields = ["matrix", "training_manifest", "registration_report", "corpus_manifest"]
if report_schema == operational_schema:
    artifact_fields.extend(
        ("regression_manifest", "regression_dataset", "regression_report")
    )
for field in artifact_fields:
    artifact = Path(str(report.get(field) or "")).expanduser().resolve()
    expected = str(report.get(f"{field}_sha256") or "")
    if not artifact.is_file() or not expected:
        raise SystemExit(1)
    digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
    if digest != expected:
        raise SystemExit(1)

if report_schema == operational_schema:
    activation_git = report.get("activation_git")
    if not isinstance(activation_git, dict) or activation_git.get("dirty") is not False:
        raise SystemExit(1)
    try:
        current_commit = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repo_root,
            check=True,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=15,
        ).stdout.strip()
        current_status = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=all"],
            cwd=repo_root,
            check=True,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=20,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        raise SystemExit(1)
    if (
        not current_commit
        or current_status
        or activation_git.get("commit") != current_commit
    ):
        raise SystemExit(1)

    regression_path = Path(str(report.get("regression_report") or "")).expanduser().resolve()
    regression_dataset_path = Path(
        str(report.get("regression_dataset") or "")
    ).expanduser().resolve()
    registration_path = Path(
        str(report.get("registration_report") or "")
    ).expanduser().resolve()
    OperationalActivationError = RuntimeError
    try:
        regression = json.loads(regression_path.read_text(encoding="utf-8"))
        registration = json.loads(registration_path.read_text(encoding="utf-8"))
        sys.path.insert(0, str(repo_root / "tools"))
        from activate_guarded_semantic_model import (  # pylint: disable=import-error
            DEFAULT_MAX_BENCHMARK_AGE_SECONDS,
            OperationalActivationError,
            validate_current_benchmark,
        )

        current_evidence = validate_current_benchmark(
            regression=regression,
            regression_dataset_path=regression_dataset_path,
            registration_path=registration_path,
            model_name=model,
            ollama_id=str(report.get("ollama_model_id") or ""),
            gguf_sha256=str(report.get("gguf_sha256") or ""),
            endpoint=endpoint,
            registered_endpoint=str(registration.get("endpoint") or ""),
            current_git={"commit": current_commit, "dirty": False},
            max_age_seconds=DEFAULT_MAX_BENCHMARK_AGE_SECONDS,
            now=lambda: datetime.now(timezone.utc),
        )
    except (
        ImportError,
        OSError,
        UnicodeError,
        json.JSONDecodeError,
        OperationalActivationError,
        ValueError,
    ):
        raise SystemExit(1)

    recorded_evidence = report.get("benchmark_evidence")
    if not isinstance(recorded_evidence, dict):
        raise SystemExit(1)
    for key in (
        "generated_at",
        "source_git",
        "inputs",
        "endpoint",
        "measured_payload_sha256",
    ):
        if recorded_evidence.get(key) != current_evidence.get(key):
            raise SystemExit(1)
PY
  then
    set -a
    # shellcheck disable=SC1090
    source "$prepared_semantic_env"
    set +a
    if [[ "$semantic_guarded_cloud_mode" == "1" ]]; then
      export TFG_SEMANTIC_BACKEND="${semantic_guarded_cloud_backend,,}"
      export VOICE_GATEWAY_SEMANTIC_INTERPRETER_BACKEND="$semantic_guarded_cloud_backend"
    else
      export VOICE_GATEWAY_SEMANTIC_INTERPRETER_BACKEND="${TFG_SEMANTIC_BACKEND:-local_model}"
    fi
  else
    force_rules_semantic_backend
    printf '[WARN] Contrato semantico local ignorado: falta promocion valida para %s.\n' \
      "$prepared_semantic_env" >&2
  fi
elif [[ -f "$prepared_semantic_env" && "$semantic_git_clean" != "1" ]]; then
  printf '[WARN] Contrato semantico local ignorado: el worktree no esta limpio.\n' >&2
elif [[ "$semantic_contract_candidate" == "1" ]]; then
  printf '[WARN] Contrato semantico local ignorado: falta promocion valida para %s.\n' \
    "$prepared_semantic_env" >&2
elif [[ "$semantic_explicit_cloud_mode" == "1" ]]; then
  # Direct backend selection is the cloud-only mode; TFG_SEMANTIC_BACKEND from
  # .env alone is deliberately insufficient when no guarded local contract exists.
  export TFG_SEMANTIC_BACKEND="${semantic_explicit_cloud_backend,,}"
  export VOICE_GATEWAY_SEMANTIC_INTERPRETER_BACKEND="$semantic_explicit_cloud_backend"
fi
