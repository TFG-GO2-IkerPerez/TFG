#!/usr/bin/env bash
set -euo pipefail

wsl_root="${HOME}/TFG"
target_dir="${wsl_root}/downloads/unitree"

mkdir -p "$target_dir"
cd "$target_dir"

repos=(
  "unitree_sdk2|https://github.com/unitreerobotics/unitree_sdk2.git"
  "unitree_sdk2_python|https://github.com/unitreerobotics/unitree_sdk2_python.git"
  "unitree_ros2|https://github.com/unitreerobotics/unitree_ros2.git"
  "unitree_mujoco|https://github.com/unitreerobotics/unitree_mujoco.git"
)

for repo_entry in "${repos[@]}"; do
  name="${repo_entry%%|*}"
  url="${repo_entry##*|}"
  if [[ -d "$name/.git" ]]; then
    git -C "$name" fetch --all --tags --prune
    git -C "$name" pull --ff-only
  else
    git clone "$url" "$name"
  fi
done

echo "Repos Unitree listos en $target_dir"
