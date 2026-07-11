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
if report.get("schema") != "tfg.semantic-model-promotion.v1":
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

boundary = report.get("execution_boundary") or {}
if any(
    boundary.get(key) is not False
    for key in ("may_publish_ros", "may_call_task_manager", "may_generate_motion_command")
):
    raise SystemExit(1)

for field in ("matrix", "training_manifest", "registration_report", "corpus_manifest"):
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
