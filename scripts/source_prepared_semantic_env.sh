#!/usr/bin/env bash

# Source only a local semantic contract accepted by the release gate.
prepared_semantic_env="${TFG_PREPARED_SEMANTIC_ENV:-${repo_root:?repo_root is required}/var/semantic/local_model.env}"
semantic_promotion_report="${TFG_SEMANTIC_PROMOTION_REPORT:-${repo_root}/var/semantic/model_promotion.json}"
if [[ -f "$prepared_semantic_env" ]]; then
  semantic_contract_python="${PYTHON:-python3}"
  if "$semantic_contract_python" - "$prepared_semantic_env" "$semantic_promotion_report" <<'PY'
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path


env_path = Path(sys.argv[1]).expanduser().resolve()
report_path = Path(sys.argv[2]).expanduser().resolve()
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
PY
  then
    set -a
    # shellcheck disable=SC1090
    source "$prepared_semantic_env"
    set +a
  else
    printf '[WARN] Contrato semantico local ignorado: falta promocion valida para %s.\n' \
      "$prepared_semantic_env" >&2
  fi
fi
