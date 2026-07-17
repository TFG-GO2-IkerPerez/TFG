#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
output_dir="$repo_root/var/host_audit/latest"
python_bin="$repo_root/.venv/bin/python"
default_piper="$repo_root/.venv/bin/piper"
default_model="$repo_root/.deps/piper/voices/es_ES-davefx-medium.onnx"
default_config="$repo_root/.deps/piper/voices/es_ES-davefx-medium.onnx.json"
mkdir -p "$output_dir"

status="PASS"
checks_file="$(mktemp)"
trap 'rm -f "$checks_file"' EXIT

append_check() {
  local level="$1"
  local name="$2"
  local detail="$3"
  python3 - <<'PY' "$checks_file" "$level" "$name" "$detail"
import json
import pathlib
import sys

path = pathlib.Path(sys.argv[1])
records = json.loads(path.read_text(encoding="utf-8")) if path.exists() and path.stat().st_size else []
records.append({"name": sys.argv[3], "status": sys.argv[2], "detail": sys.argv[4]})
path.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
PY
  if [[ "$level" == "FAIL" ]]; then
    status="FAIL"
  elif [[ "$level" == "WARN" && "$status" != "FAIL" ]]; then
    status="WARN"
  fi
}

if [[ -x "$python_bin" ]]; then
  append_check "PASS" "python_venv" "$python_bin"
else
  append_check "FAIL" "python_venv" ".venv no existe o no es ejecutable."
fi

piper_command="${VOICE_GATEWAY_PIPER_COMMAND:-$default_piper}"
if [[ -x "$piper_command" ]]; then
  append_check "PASS" "piper_command" "$piper_command"
elif command -v piper >/dev/null 2>&1; then
  append_check "PASS" "piper_command" "$(command -v piper)"
else
  append_check "FAIL" "piper_command" "Piper local no esta instalado; TTS queda no disponible y el control de texto sigue operativo."
fi

piper_model="${VOICE_GATEWAY_PIPER_MODEL:-$default_model}"
if [[ -s "$piper_model" ]]; then
  append_check "PASS" "piper_model" "$piper_model"
else
  append_check "FAIL" "piper_model" "Falta modelo Piper local: $piper_model"
fi

piper_config="${VOICE_GATEWAY_PIPER_CONFIG:-$default_config}"
if [[ -s "$piper_config" ]]; then
  append_check "PASS" "piper_config" "$piper_config"
else
  append_check "FAIL" "piper_config" "Falta configuracion local de la voz Piper: $piper_config"
fi

if [[ -x "$python_bin" ]]; then
  export PYTHONPATH="$repo_root/ros2_ws/src/core/intent_parser:$repo_root/ros2_ws/src/core/safety_supervisor:$repo_root/ros2_ws/src/mocks/mock_hw:$repo_root/ros2_ws/src/core/task_manager:$repo_root/ros2_ws/src/bridges/perception_bridge:$repo_root/ros2_ws/src/apps/voice_gateway${PYTHONPATH:+:$PYTHONPATH}"
  if TFG_REPO_ROOT="$repo_root" "$python_bin" - <<'PY' >/tmp/tfg_tts_status.json 2>/tmp/tfg_tts_status.err
import json
from voice_gateway.config import get_settings
from voice_gateway.tts import TTSService

service = TTSService(get_settings())
print(json.dumps(service.status().__dict__, ensure_ascii=False))
PY
  then
    append_check "PASS" "voice_gateway_tts_import" "$(cat /tmp/tfg_tts_status.json)"
  else
    append_check "FAIL" "voice_gateway_tts_import" "$(cat /tmp/tfg_tts_status.err)"
  fi
fi

summary_json="$output_dir/tts_summary.json"
summary_txt="$output_dir/tts_summary.txt"

python3 - <<'PY' "$checks_file" "$summary_json" "$summary_txt" "$status"
import json
import pathlib
import sys

checks = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
report = {
    "overall_status": sys.argv[4],
    "profile": "tts",
    "checks": checks,
}
pathlib.Path(sys.argv[2]).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
pathlib.Path(sys.argv[3]).write_text("\n".join(f"[{item['status']}] {item['name']}: {item['detail']}" for item in checks) + "\n", encoding="utf-8")
print(json.dumps(report, ensure_ascii=False, indent=2))
PY

if [[ "$status" == "FAIL" ]]; then
  exit 1
fi
if [[ "$status" == "WARN" ]]; then
  exit 2
fi
