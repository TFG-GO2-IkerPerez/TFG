#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "ffmpeg no esta instalado. Ejecuta primero como root: apt-get install -y ffmpeg" >&2
  exit 1
fi

if [[ ! -x "$repo_root/.venv/bin/python" ]]; then
  echo "Falta la .venv del repo. Ejecuta primero ./scripts/bootstrap_dev.sh" >&2
  exit 1
fi

"$repo_root/.venv/bin/pip" install "faster-whisper" "vosk"

echo "Runtime ASR instalado en $repo_root/.venv"
