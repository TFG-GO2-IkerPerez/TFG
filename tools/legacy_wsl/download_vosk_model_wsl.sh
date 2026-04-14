#!/usr/bin/env bash
set -euo pipefail

wsl_root="${HOME}/TFG"
target_root="${wsl_root}/downloads/models/vosk"
model_name="${1:-vosk-model-small-es-0.42}"
model_url="${2:-https://alphacephei.com/vosk/models/${model_name}.zip}"

mkdir -p "$target_root"
archive_path="${target_root}/${model_name}.zip"
extract_path="${target_root}/${model_name}"

if [[ ! -f "$archive_path" ]]; then
  curl -L "$model_url" -o "$archive_path"
fi

if [[ ! -d "$extract_path" ]]; then
  python3 - <<PY
from pathlib import Path
from zipfile import ZipFile

archive = Path(r"$archive_path")
target = Path(r"$target_root")
with ZipFile(archive, "r") as zip_file:
    zip_file.extractall(target)
PY
fi

echo "Modelo Vosk listo en $extract_path"
