#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
scenario="lab_semantic"
map_dir="$repo_root/config/maps"
args=("$@")

for ((index = 0; index < ${#args[@]}; index++)); do
  case "${args[$index]}" in
    --scenario)
      scenario="${args[$((index + 1))]:?Falta escenario}"
      ;;
    --map-dir)
      map_dir="${args[$((index + 1))]:?Falta directorio de mapa}"
      ;;
  esac
done

python3 "$repo_root/tools/sim_world_generator.py" "$@"
if [[ "$scenario" == "lab_semantic" && "$map_dir" == "$repo_root/config/maps" ]]; then
  preview="$repo_root/docs/assets/tfg_semantic_map_definitive.svg"
else
  preview="$map_dir/tfg_semantic_map_preview.svg"
fi
python3 "$repo_root/tools/render_semantic_map_preview.py" \
  --scenario "$scenario" \
  --output "$preview"
