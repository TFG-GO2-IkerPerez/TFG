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

activate_guarded_cloud_backend() {
  clear_prepared_semantic_env
  export TFG_SEMANTIC_BACKEND="${semantic_guarded_cloud_backend,,}"
  export VOICE_GATEWAY_SEMANTIC_INTERPRETER_BACKEND="$semantic_guarded_cloud_backend"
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

if [[ -f "$prepared_semantic_env" ]]; then
  semantic_contract_python="${PYTHON:-python3}"
  if "$semantic_contract_python" - "$prepared_semantic_env" "$semantic_promotion_report" "$repo_root" <<'PY'
from __future__ import annotations

import hashlib
import json
import sys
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
    if (
        not isinstance(activation_git, dict)
        or not str(activation_git.get("commit") or "").strip()
        or activation_git.get("dirty") is not False
    ):
        raise SystemExit(1)
    recorded_evidence = report.get("benchmark_evidence")
    if not isinstance(recorded_evidence, dict):
        raise SystemExit(1)
    source_git = recorded_evidence.get("source_git")
    if not isinstance(source_git, dict) or source_git != activation_git:
        raise SystemExit(1)
    if recorded_evidence.get("endpoint") != endpoint:
        raise SystemExit(1)
    if not str(recorded_evidence.get("generated_at") or "").strip():
        raise SystemExit(1)
    if not str(recorded_evidence.get("measured_payload_sha256") or "").strip():
        raise SystemExit(1)

    # A promoted model is a static artifact. Runtime compatibility follows the
    # exact semantic inputs that produced its evidence, not unrelated Git HEAD
    # changes or the age of a successful benchmark. Release gates remain free
    # to require clean exact-HEAD evidence independently.
    inputs = recorded_evidence.get("inputs")
    if not isinstance(inputs, dict) or not inputs:
        raise SystemExit(1)
    for value in inputs.values():
        if not isinstance(value, dict):
            raise SystemExit(1)
        path = Path(str(value.get("path") or "")).expanduser().resolve()
        expected = str(value.get("sha256") or "")
        if not path.is_file() or not expected:
            raise SystemExit(1)
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise SystemExit(1)
PY
  then
    set -a
    # shellcheck disable=SC1090
    source "$prepared_semantic_env"
    set +a
    # The promoted model belongs to the active runtime. Keep it resident until
    # the matching stop script unloads it instead of silently expiring after
    # 30 minutes. Operators may still request a finite Ollama duration.
    export VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_KEEP_ALIVE="${TFG_SEMANTIC_RUNTIME_KEEP_ALIVE:--1}"
    if [[ "$semantic_guarded_cloud_mode" == "1" ]]; then
      export TFG_SEMANTIC_BACKEND="${semantic_guarded_cloud_backend,,}"
      export VOICE_GATEWAY_SEMANTIC_INTERPRETER_BACKEND="$semantic_guarded_cloud_backend"
    else
      export VOICE_GATEWAY_SEMANTIC_INTERPRETER_BACKEND="${TFG_SEMANTIC_BACKEND:-local_model}"
    fi
  else
    if [[ "$semantic_guarded_cloud_mode" == "1" ]]; then
      activate_guarded_cloud_backend
    else
      force_rules_semantic_backend
    fi
    printf '[WARN] Contrato semantico local ignorado: falta promocion valida para %s.\n' \
      "$prepared_semantic_env" >&2
  fi
elif [[ "$semantic_contract_candidate" == "1" ]]; then
  if [[ "$semantic_guarded_cloud_mode" == "1" ]]; then
    activate_guarded_cloud_backend
  fi
  printf '[WARN] Contrato semantico local ignorado: falta promocion valida para %s.\n' \
    "$prepared_semantic_env" >&2
elif [[ "$semantic_guarded_cloud_mode" == "1" ]]; then
  activate_guarded_cloud_backend
fi
