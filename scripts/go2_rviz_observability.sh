#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
rviz_config="$repo_root/config/rviz/go2_observability.rviz"

# shellcheck disable=SC1091
source "$repo_root/scripts/source_unitree_go2_env.sh"

if [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
  echo "[SKIP] No hay DISPLAY/WAYLAND_DISPLAY. Abre este script desde el escritorio Ubuntu local." >&2
  exit 2
fi

if [[ ! -f "$rviz_config" ]]; then
  echo "No existe la configuracion RViz: $rviz_config" >&2
  exit 1
fi

exec rviz2 -d "$rviz_config"
