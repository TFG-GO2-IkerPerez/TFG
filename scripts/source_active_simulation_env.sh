#!/usr/bin/env bash

# Debe cargarse con `source`. Alinea clientes ROS abiertos despues del launcher
# con el dominio y el transporte DDS exactos de la simulacion activa.
_tfg_sim_repo_root="${repo_root:-${TFG_REPO_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}}"
_tfg_sim_runtime_env="${TFG_ACTIVE_SIMULATION_ENV:-${_tfg_sim_repo_root}/var/voice_nav2_demo/latest/runtime.env}"

_tfg_sim_explicit_localhost="${TFG_SIM_ROS_LOCALHOST_ONLY-}"
_tfg_sim_explicit_domain="${TFG_SIM_ROS_DOMAIN_ID-}"
_tfg_sim_explicit_uri="${TFG_SIM_CYCLONEDDS_URI-}"
_tfg_sim_has_localhost="${TFG_SIM_ROS_LOCALHOST_ONLY+x}"
_tfg_sim_has_domain="${TFG_SIM_ROS_DOMAIN_ID+x}"
_tfg_sim_has_uri="${TFG_SIM_CYCLONEDDS_URI+x}"

if [[ -f "$_tfg_sim_runtime_env" ]]; then
  # Archivo generado exclusivamente por run_voice_nav2_demo.sh.
  # shellcheck disable=SC1090
  source "$_tfg_sim_runtime_env"
fi

[[ -z "$_tfg_sim_has_localhost" ]] || TFG_SIM_ROS_LOCALHOST_ONLY="$_tfg_sim_explicit_localhost"
[[ -z "$_tfg_sim_has_domain" ]] || TFG_SIM_ROS_DOMAIN_ID="$_tfg_sim_explicit_domain"
[[ -z "$_tfg_sim_has_uri" ]] || TFG_SIM_CYCLONEDDS_URI="$_tfg_sim_explicit_uri"

export ROS_LOCALHOST_ONLY="${TFG_SIM_ROS_LOCALHOST_ONLY:-${ROS_LOCALHOST_ONLY:-1}}"
export ROS_DOMAIN_ID="${TFG_SIM_ROS_DOMAIN_ID:-${ROS_DOMAIN_ID:-42}}"
export RMW_IMPLEMENTATION="${RMW_IMPLEMENTATION:-rmw_cyclonedds_cpp}"
if [[ -n "${TFG_SIM_CYCLONEDDS_URI:-}" ]]; then
  export CYCLONEDDS_URI="$TFG_SIM_CYCLONEDDS_URI"
else
  unset CYCLONEDDS_URI
fi

unset _tfg_sim_repo_root _tfg_sim_runtime_env
unset _tfg_sim_explicit_localhost _tfg_sim_explicit_domain _tfg_sim_explicit_uri
unset _tfg_sim_has_localhost _tfg_sim_has_domain _tfg_sim_has_uri
