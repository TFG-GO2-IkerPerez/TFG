#!/usr/bin/env bash
set -euo pipefail

if ! grep -qiE "(microsoft|wsl)" /proc/version 2>/dev/null; then
  echo "Este script solo soporta WSL2." >&2
  exit 1
fi

target_user="${SUDO_USER:-${USER:-$(id -un)}}"
target_home="$(getent passwd "$target_user" | cut -d: -f6)"
config_dir="${target_home}/.config/tfg"
graphics_env="${config_dir}/wsl.graphics.env"
target_bashrc="${target_home}/.bashrc"
marker_begin="# >>> TFG WSL graphics >>>"
marker_end="# <<< TFG WSL graphics <<<"

gpu_name=""
if command -v nvidia-smi >/dev/null 2>&1; then
  gpu_name="$(nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null | head -n1 | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
fi

if [[ -z "$gpu_name" ]]; then
  echo "No se ha detectado una GPU NVIDIA usable desde WSL. No se escribira configuracion grafica adicional."
  exit 0
fi

mkdir -p "$config_dir"
touch "$target_bashrc"
cat >"$graphics_env" <<EOF
export MESA_D3D12_DEFAULT_ADAPTER_NAME='$gpu_name'
EOF

if [[ -f "$target_bashrc" ]] && ! grep -Fq "$marker_begin" "$target_bashrc"; then
  cat >>"$target_bashrc" <<EOF

$marker_begin
if [ -f "$graphics_env" ]; then
  . "$graphics_env"
fi
$marker_end
EOF
fi

export MESA_D3D12_DEFAULT_ADAPTER_NAME="$gpu_name"

echo "Adaptador grafico preferido configurado para WSLg: $gpu_name"
echo "Archivo generado: $graphics_env"

if command -v glxinfo >/dev/null 2>&1; then
  default_renderer="$(glxinfo -B 2>/dev/null | awk -F': ' '/OpenGL renderer string/{print $2; exit}')"
  forced_renderer="$(MESA_D3D12_DEFAULT_ADAPTER_NAME="$gpu_name" glxinfo -B 2>/dev/null | awk -F': ' '/OpenGL renderer string/{print $2; exit}')"
  if [[ -n "$default_renderer" ]]; then
    echo "Renderer OpenGL actual: $default_renderer"
  fi
  if [[ -n "$forced_renderer" ]]; then
    echo "Renderer OpenGL con preferencia NVIDIA: $forced_renderer"
  fi
fi
