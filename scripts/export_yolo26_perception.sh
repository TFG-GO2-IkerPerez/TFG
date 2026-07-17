#!/usr/bin/env bash
set -Eeuo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="${TFG_YOLO26_PYTHON:-$repo_root/.deps/perception-venv/bin/python}"
config="${TFG_YOLO26_PIPELINE_CONFIG:-$repo_root/config/perception/yolo26_lab_dataset.yaml}"

usage() {
  cat <<'EOF'
Uso:
  ./scripts/export_yolo26_perception.sh PESOS EVALUACION ACEPTACION SALIDA [FORMATO...]

Genera un bundle local verificable despues de entrenar, evaluar y superar la
puerta por clase. ONNX es el formato por defecto; `engine` (TensorRT) requiere
un host CUDA/TensorRT compatible.

Ejemplo:
  ./scripts/export_yolo26_perception.sh \
    var/yolo26/runs/model/weights/best.pt \
    var/yolo26/evaluation.json \
    var/yolo26/acceptance.json \
    .deps/perception/deployment onnx
EOF
}

if [[ $# -lt 4 ]]; then
  usage >&2
  exit 2
fi

weights="$1"
evaluation="$2"
acceptance="$3"
output="$4"
shift 4
formats=("$@")
if [[ ${#formats[@]} -eq 0 ]]; then
  formats=(onnx)
fi

if [[ ! -x "$python_bin" ]]; then
  python_bin="$(command -v python3)"
fi

exec "$python_bin" "$repo_root/tools/export_yolo26_lab.py" export \
  --config "$config" \
  --weights "$weights" \
  --evaluation-report "$evaluation" \
  --acceptance-report "$acceptance" \
  --output "$output" \
  --formats "${formats[@]}" \
  --report "$output/export_report.json"
