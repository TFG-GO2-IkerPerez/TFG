#!/usr/bin/env bash

if [[ -n "${TFG_NVIDIA_RUNTIME_GUARD_SOURCED:-}" ]]; then
  return 0
fi
TFG_NVIDIA_RUNTIME_GUARD_SOURCED=1

tfg_nvidia_loaded_driver_version() {
  if [[ -n "${TFG_NVIDIA_GUARD_LOADED_VERSION:-}" ]]; then
    printf '%s\n' "$TFG_NVIDIA_GUARD_LOADED_VERSION"
    return 0
  fi

  local version_file="${TFG_NVIDIA_PROC_VERSION_FILE:-/proc/driver/nvidia/version}"
  [[ -r "$version_file" ]] || return 1
  grep -oE '[0-9]+\.[0-9]+(\.[0-9]+)?' "$version_file" | head -n1
}

tfg_nvidia_installed_driver_version() {
  if [[ -n "${TFG_NVIDIA_GUARD_INSTALLED_VERSION:-}" ]]; then
    printf '%s\n' "$TFG_NVIDIA_GUARD_INSTALLED_VERSION"
    return 0
  fi

  local modinfo_bin="${TFG_NVIDIA_MODINFO_BIN:-modinfo}"
  command -v "$modinfo_bin" >/dev/null 2>&1 || return 1
  "$modinfo_bin" -F version nvidia 2>/dev/null | head -n1
}

# Returns success only when a mismatch was found and writes its explanation.
tfg_nvidia_runtime_mismatch_detail() {
  local loaded_version=""
  local installed_version=""
  loaded_version="$(tfg_nvidia_loaded_driver_version 2>/dev/null || true)"
  installed_version="$(tfg_nvidia_installed_driver_version 2>/dev/null || true)"

  if [[ -n "$loaded_version" && -n "$installed_version" && "$loaded_version" != "$installed_version" ]]; then
    printf 'modulo cargado %s, modulo instalado %s' "$loaded_version" "$installed_version"
    return 0
  fi

  if [[ "${TFG_NVIDIA_GUARD_SKIP_SMI:-0}" == "1" ]]; then
    return 1
  fi

  local nvidia_smi_bin="${TFG_NVIDIA_SMI_BIN:-nvidia-smi}"
  command -v "$nvidia_smi_bin" >/dev/null 2>&1 || return 1
  local smi_output=""
  if ! smi_output="$("$nvidia_smi_bin" --query-gpu=driver_version --format=csv,noheader 2>&1)"; then
    if grep -qiE 'driver/library version mismatch|failed to initialize nvml' <<<"$smi_output"; then
      printf '%s' "${smi_output//$'\n'/; }"
      return 0
    fi
  fi
  return 1
}

tfg_require_consistent_nvidia_runtime() {
  local detail=""
  if ! detail="$(tfg_nvidia_runtime_mismatch_detail)"; then
    return 0
  fi

  echo "[FAIL] Runtime NVIDIA incoherente: $detail." >&2
  echo "[FAIL] Reinicia Ubuntu antes de arrancar Gazebo o RViz; no reinstales ni repitas el arranque." >&2
  return 1
}
