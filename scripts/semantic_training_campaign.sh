#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
source "$repo_root/scripts/lib/systemd_unit_renderer.sh"
campaign="${TFG_SEMANTIC_CAMPAIGN:-hri-qwen3-1.7b-v6}"
profile="${TFG_SEMANTIC_PROFILE:-final}"
corpus_manifest="${TFG_SEMANTIC_CORPUS_MANIFEST:-$repo_root/var/semantic/corpus/manifest.json}"
state_dir="${repo_root}/var/semantic/campaigns/${campaign}"
campaign_env="${state_dir}/campaign.env"
console_log="${state_dir}/systemd-console.log"
manifest="${state_dir}/campaign_manifest.json"
release_manifest="${state_dir}/release-controller.json"
unit_template="${repo_root}/systemd/tfg-semantic-campaign@.service"
release_unit_template="${repo_root}/systemd/tfg-semantic-release@.service"
ollama_dropin_template="${repo_root}/systemd/ollama-tfg-semantic.conf"
unit_dir="$(tfg_systemd_unit_dir)"
installed_unit="${unit_dir}/tfg-semantic-campaign@.service"
installed_release_unit="${unit_dir}/tfg-semantic-release@.service"
ollama_dropin_dir="${unit_dir}/ollama.service.d"
installed_ollama_dropin="${ollama_dropin_dir}/tfg-semantic.conf"
unit="tfg-semantic-campaign@${campaign}.service"
release_unit="tfg-semantic-release@${campaign}.service"
action="${1:-status}"
ollama_config_changed="no"

if (($# > 0)); then
  shift
fi

require_systemd_system() {
  if ! command -v systemctl >/dev/null 2>&1 || ! systemctl show-environment >/dev/null 2>&1; then
    printf 'ERROR: the system systemd manager is required for persistent campaigns.\n' >&2
    exit 2
  fi
}

require_tooling() {
  local tool
  for tool in bash curl install jq sudo systemd-analyze timeout; do
    if ! command -v "${tool}" >/dev/null 2>&1; then
      printf 'ERROR: required tool not found: %s\n' "${tool}" >&2
      exit 2
    fi
  done
}

validate_campaign_name() {
  if [[ ! "${campaign}" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]]; then
    printf 'ERROR: invalid campaign name for a systemd instance: %s\n' "${campaign}" >&2
    exit 2
  fi
}

validate_profile() {
  case "${profile}" in
    all|balanced|capacity|conservative|final) ;;
    *)
      printf 'ERROR: invalid semantic training profile: %s\n' "${profile}" >&2
      exit 2
      ;;
  esac
}

write_campaign_profile() {
  local expected temporary
  if [[ "$corpus_manifest" != /* || "$corpus_manifest" == *$'\n'* ]]; then
    printf 'ERROR: semantic corpus manifest must be an absolute local path: %s\n' "$corpus_manifest" >&2
    exit 2
  fi
  if [[ ! -f "$corpus_manifest" ]]; then
    printf 'ERROR: semantic corpus manifest not found: %s\n' "$corpus_manifest" >&2
    exit 2
  fi
  expected="$(printf 'TFG_SEMANTIC_PROFILE=%s\nTFG_SEMANTIC_CORPUS_MANIFEST=%s' "$profile" "$corpus_manifest")"
  mkdir -p "${state_dir}"
  if [[ -f "${campaign_env}" ]]; then
    if [[ "$(tr -d '\r' <"${campaign_env}")" != "${expected}" ]]; then
      printf 'ERROR: campaign profile is immutable after creation: %s\n' "${campaign_env}" >&2
      exit 2
    fi
    return
  fi
  temporary="${campaign_env}.tmp.$$"
  printf '%s\n' "${expected}" >"${temporary}"
  chmod 0600 "${temporary}"
  mv "${temporary}" "${campaign_env}"
}

campaign_is_complete() {
  [[ -f "${manifest}" ]] && [[ "$(jq -r '.status // empty' "${manifest}")" == "complete" ]]
}

install_unit() {
  require_systemd_system
  require_tooling
  local source target unit_changed="no"
  for source in \
    "${unit_template}" \
    "${release_unit_template}" \
    "${ollama_dropin_template}"; do
    if [[ ! -f "${source}" ]]; then
      printf 'ERROR: unit template not found: %s\n' "${source}" >&2
      exit 2
    fi
  done
  for source in "${unit_template}" "${release_unit_template}"; do
    target="${unit_dir}/$(basename "${source}")"
    tfg_install_systemd_unit_template "${source}" "${target}" "$repo_root"
    if [[ "$TFG_SYSTEMD_UNIT_CHANGED" == "yes" ]]; then
      unit_changed="yes"
    fi
  done
  sudo install -d -o root -g root -m 0755 "${ollama_dropin_dir}"
  if [[ ! -f "${installed_ollama_dropin}" ]] \
    || ! cmp -s "${ollama_dropin_template}" "${installed_ollama_dropin}"; then
    sudo install -o root -g root -m 0644 \
      "${ollama_dropin_template}" "${installed_ollama_dropin}"
    ollama_config_changed="yes"
    unit_changed="yes"
  fi
  if [[ "$unit_changed" == "yes" ]]; then
    sudo systemctl daemon-reload
  fi
}

ensure_ollama_runtime_config() {
  if [[ "${ollama_config_changed}" == "yes" ]]; then
    sudo systemctl restart ollama.service
  else
    sudo systemctl start ollama.service
  fi
  if ! timeout 90 bash -c \
    'until curl -fsS --max-time 2 http://127.0.0.1:11434/api/version >/dev/null; do sleep 1; done'; then
    printf 'ERROR: Ollama did not become ready with the bounded runtime config.\n' >&2
    exit 2
  fi
}

unit_main_pid() {
  local service="${1:-${unit}}"
  systemctl show "${service}" -p MainPID --value 2>/dev/null || true
}

print_manifest_status() {
  if [[ -f "${manifest}" ]] && command -v jq >/dev/null 2>&1; then
    jq '{campaign,status,ok,updated_at,error,matrix,profiles:(.profiles | with_entries(.value |= {status,model_name,resume_checkpoint,ollama_model_id}))}' "${manifest}"
  elif [[ -f "${manifest}" ]]; then
    printf 'Manifest: %s\n' "${manifest}"
  else
    printf 'Manifest not created yet: %s\n' "${manifest}"
  fi
}

print_checkpoint_status() {
  if [[ ! -f "${manifest}" ]]; then
    printf 'ERROR: campaign manifest not found: %s\n' "${manifest}" >&2
    exit 2
  fi
  command -v jq >/dev/null 2>&1 || {
    printf 'ERROR: required tool not found: jq\n' >&2
    exit 2
  }

  while IFS=$'\t' read -r profile status output; do
    local_state=""
    latest_step=-1
    if [[ -d "${output}/checkpoints" ]]; then
      shopt -s nullglob
      for candidate in "${output}/checkpoints"/checkpoint-*/trainer_state.json; do
        candidate_step="$(jq -r '.global_step // -1' "${candidate}" 2>/dev/null || printf '%s' -1)"
        if [[ "${candidate_step}" =~ ^[0-9]+$ ]] && (( candidate_step > latest_step )); then
          latest_step="${candidate_step}"
          local_state="${candidate}"
        fi
      done
      shopt -u nullglob
    fi

    if [[ -n "${local_state}" ]]; then
      jq -c \
        --arg profile "${profile}" \
        --arg status "${status}" \
        --arg trainer_state "${local_state}" \
        '{profile:$profile,status:$status,global_step:(.global_step // 0),epoch:(.epoch // 0),best_eval_loss:(.best_metric // null),best_model_checkpoint:(.best_model_checkpoint // null),trainer_state:$trainer_state}' \
        "${local_state}"
    else
      jq -cn \
        --arg profile "${profile}" \
        --arg status "${status}" \
        '{profile:$profile,status:$status,global_step:0,epoch:0,best_eval_loss:null,best_model_checkpoint:null,trainer_state:null}'
    fi
  done < <(
    jq -r \
      '.profiles | to_entries[] | [.key, (.value.status // "pending"), (.value.output // "")] | @tsv' \
      "${manifest}"
  )
}

case "${action}" in
  install)
    install_unit
    printf '[PASS] Semantic service units materialized without starting them.\n'
    ;;
  start)
    validate_campaign_name
    validate_profile
    write_campaign_profile
    install_unit
    ensure_ollama_runtime_config
    if campaign_is_complete; then
      sudo systemctl reset-failed "${release_unit}" 2>/dev/null || true
      sudo systemctl enable --now "${release_unit}"
      printf 'Campaign already complete; retained training will not run again.\n'
      printf '[PASS] Persistent release controller started: %s\n' "${release_unit}"
      exit 0
    fi
    # A new instance is not loaded yet; resetting its failed state is optional.
    sudo systemctl reset-failed "${unit}" 2>/dev/null || true
    sudo systemctl enable --now "${unit}" "${release_unit}"
    printf '[PASS] Persistent semantic campaign and release controller started.\n'
    printf 'Train:  %s\n' "${unit}"
    printf 'Release:%s\n' "${release_unit}"
    printf 'Status: %s status\n' "$0"
    printf 'Steps:  %s checkpoints\n' "$0"
    printf 'Logs:   %s logs\n' "$0"
    ;;
  status)
    validate_campaign_name
    require_systemd_system
    systemctl show "${unit}" \
      -p Id -p LoadState -p ActiveState -p SubState -p MainPID -p NRestarts -p Result -p ControlGroup || true
    systemctl show "${release_unit}" \
      -p Id -p LoadState -p ActiveState -p SubState -p MainPID -p NRestarts -p Result -p ControlGroup || true
    print_manifest_status
    if [[ -f "${release_manifest}" ]]; then
      jq '{campaign,status,ok,updated_at,error,selected_model,runtime_activated}' "${release_manifest}"
    fi
    ;;
  checkpoints)
    validate_campaign_name
    print_checkpoint_status
    ;;
  logs)
    if [[ ! -f "${console_log}" ]]; then
      printf 'ERROR: console log not found: %s\n' "${console_log}" >&2
      exit 2
    fi
    tail -n "${TFG_SEMANTIC_LOG_LINES:-120}" "${console_log}"
    ;;
  stop)
    validate_campaign_name
    require_systemd_system
    sudo systemctl stop "${release_unit}" "${unit}"
    printf 'Interrupt requested through systemd. Training remains resumable.\n'
    ;;
  retry-dev)
    validate_campaign_name
    require_systemd_system
    require_tooling
    install_unit
    ensure_ollama_runtime_config
    sudo systemctl stop "${release_unit}" "${unit}"
    "$repo_root/.venv/bin/python" \
      "$repo_root/tools/retry_semantic_dev_evaluation.py" \
      --repo-root "$repo_root" \
      --campaign "$campaign"
    sudo systemctl reset-failed "${unit}" "${release_unit}" 2>/dev/null || true
    sudo systemctl enable --now "${unit}" "${release_unit}"
    printf '[PASS] Transient DEV evidence archived; persistent retry started.\n'
    ;;
  verify)
    validate_campaign_name
    require_systemd_system
    require_tooling
    tfg_verify_installed_systemd_unit_template \
      "${unit_template}" "${installed_unit}" "$repo_root"
    tfg_verify_installed_systemd_unit_template \
      "${release_unit_template}" "${installed_release_unit}" "$repo_root"
    if [[ ! -f "${installed_ollama_dropin}" ]] \
      || ! cmp -s "${ollama_dropin_template}" "${installed_ollama_dropin}"; then
      printf 'ERROR: installed Ollama semantic drop-in is missing or stale.\n' >&2
      exit 2
    fi
    if campaign_is_complete; then
      printf '[PASS] Campaign is complete; service launch is intentionally inhibited.\n'
      exit 0
    fi
    for service in "${unit}" "${release_unit}"; do
      if ! systemctl is-enabled "${service}" >/dev/null 2>&1; then
        printf 'ERROR: service is not enabled for manager restart/boot: %s\n' "${service}" >&2
        exit 2
      fi
    done
    for service in "${unit}" "${release_unit}"; do
      main_pid="$(unit_main_pid "${service}")"
      if [[ "${main_pid}" =~ ^[1-9][0-9]*$ ]]; then
        cgroup="$(cat "/proc/${main_pid}/cgroup")"
        if [[ "${cgroup}" == *"app-org.gnome.Terminal"* ]] || [[ "${cgroup}" == *"vte-spawn"* ]]; then
          printf 'ERROR: %s is attached to a terminal cgroup.\n' "${service}" >&2
          exit 2
        fi
        if [[ "${cgroup}" != *"${service}"* ]]; then
          printf 'ERROR: service cgroup does not match %s\n' "${service}" >&2
          exit 2
        fi
      fi
    done
    printf '[PASS] systemd persistence contract is valid for %s.\n' "${campaign}"
    ;;
  disable)
    validate_campaign_name
    require_systemd_system
    sudo systemctl disable --now "${release_unit}" "${unit}"
    printf '[PASS] Disabled persistent semantic services for: %s\n' "${campaign}"
    ;;
  *)
    printf 'Usage: %s {install|start|status|checkpoints|logs|stop|retry-dev|verify|disable}\n' "$0" >&2
    exit 2
    ;;
esac
