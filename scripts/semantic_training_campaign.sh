#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
campaign="${TFG_SEMANTIC_CAMPAIGN:-hri-qwen3-1.7b-v1}"
session_raw="${TFG_SEMANTIC_TMUX_SESSION:-tfg-semantic-${campaign}}"
# tmux canonicalizes dots and colons in session names. Use the canonical form
# everywhere so status/stop/close address the same session that start created.
session="${session_raw//[.:]/_}"
state_dir="${repo_root}/var/semantic/campaigns/${campaign}"
console_log="${state_dir}/campaign-console.log"
manifest="${state_dir}/campaign_manifest.json"
action="${1:-start}"

if (($# > 0)); then
  shift
fi

require_tmux() {
  if ! command -v tmux >/dev/null 2>&1; then
    printf 'ERROR: tmux is required for detached campaigns.\n' >&2
    exit 2
  fi
}

session_exists() {
  tmux has-session -t "${session}" 2>/dev/null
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

case "${action}" in
  start)
    require_tmux
    if session_exists; then
      printf 'ERROR: tmux session already exists: %s\n' "${session}" >&2
      printf 'Use: %s status | attach | stop | close\n' "$0" >&2
      exit 2
    fi
    mkdir -p "${state_dir}"
    "${repo_root}/scripts/run_semantic_training_campaign.sh" \
      --campaign "${campaign}" --profile all --resume "$@" >/dev/null

    runner=(
      "${repo_root}/scripts/run_semantic_training_campaign.sh"
      --campaign "${campaign}"
      --profile all
      --execute
      --resume
      "$@"
    )
    printf -v runner_command '%q ' "${runner[@]}"
    printf -v repo_quoted '%q' "${repo_root}"
    printf -v log_quoted '%q' "${console_log}"
    inner_command="set -o pipefail; cd ${repo_quoted}; ${runner_command}2>&1 | tee -a ${log_quoted}; rc=\${PIPESTATUS[0]}; printf '\\n[CAMPAIGN_EXIT] %s\\n' \"\${rc}\"; exit \"\${rc}\""
    printf -v tmux_command 'bash -lc %q' "${inner_command}"
    tmux new-session -d -s "${session}" "${tmux_command}" \; \
      set-option -t "${session}" remain-on-exit on
    printf '[PASS] Detached semantic campaign started.\n'
    printf 'Session: %s\n' "${session}"
    printf 'Status:  %s status\n' "$0"
    printf 'Attach:  %s attach\n' "$0"
    printf 'Logs:    %s logs\n' "$0"
    ;;
  status)
    require_tmux
    if session_exists; then
      tmux list-panes -t "${session}" \
        -F 'session=#{session_name} dead=#{pane_dead} exit=#{pane_dead_status} command=#{pane_current_command}'
    else
      printf 'No tmux session: %s\n' "${session}"
    fi
    print_manifest_status
    ;;
  attach)
    require_tmux
    if ! session_exists; then
      printf 'ERROR: no tmux session: %s\n' "${session}" >&2
      exit 2
    fi
    exec tmux attach-session -t "${session}"
    ;;
  logs)
    if [[ ! -f "${console_log}" ]]; then
      printf 'ERROR: console log not found: %s\n' "${console_log}" >&2
      exit 2
    fi
    tail -n "${TFG_SEMANTIC_LOG_LINES:-120}" "${console_log}"
    ;;
  stop)
    require_tmux
    if ! session_exists; then
      printf 'No active tmux session: %s\n' "${session}"
      exit 0
    fi
    tmux send-keys -t "${session}" C-c
    printf 'Interrupt requested. Wait for checkpoint cleanup, then run status.\n'
    printf 'Resume later with: %s close && %s start\n' "$0" "$0"
    ;;
  close)
    require_tmux
    if ! session_exists; then
      printf 'No tmux session to close: %s\n' "${session}"
      exit 0
    fi
    pane_dead="$(tmux display-message -p -t "${session}" '#{pane_dead}')"
    if [[ "${pane_dead}" != "1" ]]; then
      printf 'ERROR: campaign is still running; use stop first.\n' >&2
      exit 2
    fi
    tmux kill-session -t "${session}"
    printf '[PASS] Closed completed/stopped tmux session: %s\n' "${session}"
    ;;
  *)
    printf 'Usage: %s {start|status|attach|logs|stop|close} [campaign options]\n' "$0" >&2
    exit 2
    ;;
esac
