#!/usr/bin/env bash
set -euo pipefail

if [[ "${EUID}" -eq 0 ]]; then
  sudo_cmd=()
elif command -v sudo >/dev/null 2>&1; then
  sudo_cmd=(sudo)
else
  printf 'Se requieren privilegios root o sudo.\n' >&2
  exit 1
fi

keyring=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
source_list=/etc/apt/sources.list.d/nvidia-container-toolkit.list

tmp_dir="$(mktemp -d)"
trap 'rm -rf "$tmp_dir"' EXIT

curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey \
  | gpg --dearmor --yes -o "$tmp_dir/nvidia-container-toolkit-keyring.gpg"
curl -fsSL https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list \
  | sed "s#deb https://#deb [signed-by=${keyring}] https://#" \
  > "$tmp_dir/nvidia-container-toolkit.list"

"${sudo_cmd[@]}" install -m 0644 "$tmp_dir/nvidia-container-toolkit-keyring.gpg" "$keyring"
"${sudo_cmd[@]}" install -m 0644 "$tmp_dir/nvidia-container-toolkit.list" "$source_list"
"${sudo_cmd[@]}" apt-get update
"${sudo_cmd[@]}" apt-get install -y nvidia-container-toolkit
"${sudo_cmd[@]}" nvidia-ctk runtime configure --runtime=docker
"${sudo_cmd[@]}" systemctl restart docker

docker run --rm --gpus all ubuntu:22.04 \
  nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader
printf 'NVIDIA Container Toolkit configurado y validado.\n'
