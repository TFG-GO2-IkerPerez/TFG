#!/usr/bin/env bash
# Select one managed scene from the TFG OBS production collection.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ $# -ne 1 ]]; then
    echo "Uso: ./scripts/video_obs_scene.sh NOMBRE_ESCENA" >&2
    echo "Ejemplo: ./scripts/video_obs_scene.sh 05_ORBITAL_YOLO" >&2
    exit 2
fi
exec /usr/bin/python3 "$repo_root/tools/configure_obs_production.py" scene "$1"
