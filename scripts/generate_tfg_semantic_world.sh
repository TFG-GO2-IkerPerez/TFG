#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

python3 "$repo_root/tools/sim_world_generator.py" "$@"
python3 "$repo_root/tools/render_semantic_map_preview.py"
