#!/usr/bin/env bash
set -Eeuo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="${TFG_YOLO26_READINESS_PYTHON:-python3}"

if [[ ! -x "$(command -v "$python_bin" 2>/dev/null || true)" && ! -x "$python_bin" ]]; then
  echo "Python no disponible para yolo26_readiness_report: $python_bin" >&2
  exit 2
fi

exec "$python_bin" "$repo_root/tools/yolo26_readiness_report.py" "$@"
