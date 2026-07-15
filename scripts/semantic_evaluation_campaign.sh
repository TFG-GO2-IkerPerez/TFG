#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
source "$repo_root/scripts/lib/systemd_unit_renderer.sh"
campaign="${TFG_SEMANTIC_CAMPAIGN:-hri-qwen3-1.7b-v8-context-r2}"
source_campaign="${TFG_SEMANTIC_SOURCE_CAMPAIGN:-hri-qwen3-1.7b-v8}"
model="${TFG_SEMANTIC_MODEL:-tfg-semantic-hri-qwen3-1.7b-v8-final}"
corpus_manifest="${TFG_SEMANTIC_CORPUS_MANIFEST:-$repo_root/var/semantic/corpus-v8/manifest.json}"
repetitions="${TFG_SEMANTIC_DEV_REPETITIONS:-2}"
timeout_seconds="${TFG_SEMANTIC_TIMEOUT_SECONDS:-8}"
max_p95_ms="${TFG_SEMANTIC_MAX_P95_MS:-4000}"
state_root="$repo_root/var/semantic/campaigns/$campaign"
env_file="$state_root/evaluation.env"
unit="tfg-semantic-evaluation@${campaign}.service"
unit_source="$repo_root/systemd/tfg-semantic-evaluation@.service"
unit_dir="$(tfg_systemd_unit_dir)"
unit_target="$unit_dir/tfg-semantic-evaluation@.service"
ollama_source="$repo_root/systemd/ollama-tfg-semantic.conf"
ollama_dropin_dir="$unit_dir/ollama.service.d"
ollama_target="$ollama_dropin_dir/tfg-semantic.conf"
action="${1:-status}"
ollama_config_changed="no"

validate() {
  [[ "$campaign" =~ ^[a-z0-9][a-z0-9._-]*$ ]] || {
    printf 'ERROR: invalid campaign: %s\n' "$campaign" >&2
    exit 2
  }
  [[ "$source_campaign" =~ ^[a-z0-9][a-z0-9._-]*$ ]] || {
    printf 'ERROR: invalid source campaign: %s\n' "$source_campaign" >&2
    exit 2
  }
  if [[ ! "$repetitions" =~ ^[0-9]+$ ]] || ((repetitions < 2)); then
    printf 'ERROR: DEV repetitions must be at least two.\n' >&2
    exit 2
  fi
  [[ -f "$corpus_manifest" ]] || {
    printf 'ERROR: corpus manifest not found: %s\n' "$corpus_manifest" >&2
    exit 2
  }
}

require_tooling() {
  for tool in curl install jq ollama sudo systemctl systemd-analyze timeout; do
    command -v "$tool" >/dev/null || {
      printf 'ERROR: required tool not found: %s\n' "$tool" >&2
      exit 2
    }
  done
}

install_units() {
  local source unit_changed="no"
  for source in "$unit_source" "$ollama_source"; do
    if [[ ! -f "$source" ]]; then
      printf 'ERROR: unit template not found: %s\n' "$source" >&2
      exit 2
    fi
  done

  tfg_install_systemd_unit_template "$unit_source" "$unit_target" "$repo_root"
  if [[ "$TFG_SYSTEMD_UNIT_CHANGED" == "yes" ]]; then
    unit_changed="yes"
  fi

  sudo install -d -o root -g root -m 0755 "$ollama_dropin_dir"
  if [[ ! -f "$ollama_target" ]] || ! cmp -s "$ollama_source" "$ollama_target"; then
    sudo install -o root -g root -m 0644 "$ollama_source" "$ollama_target"
    ollama_config_changed="yes"
    unit_changed="yes"
  fi
  if [[ "$unit_changed" == "yes" ]]; then
    sudo systemctl daemon-reload
  fi
}

ensure_ollama_runtime_config() {
  if [[ "$ollama_config_changed" == "yes" ]]; then
    sudo systemctl restart ollama.service
  else
    sudo systemctl start ollama.service
  fi
  timeout 90 bash -c \
    'until curl -fsS --max-time 2 http://127.0.0.1:11434/api/version >/dev/null; do sleep 1; done'
}

install_runtime() {
  require_tooling
  install_units
  ensure_ollama_runtime_config
}

write_environment() {
  local commit expected temporary installed_model
  commit="$(git -C "$repo_root" rev-parse HEAD)"
  if [[ -n "$(git -C "$repo_root" status --porcelain --untracked-files=no)" ]]; then
    printf 'ERROR: evaluation requires a clean canonical checkout.\n' >&2
    exit 2
  fi
  installed_model="$(ollama list | awk -v wanted="$model" '$1 == wanted || $1 == wanted ":latest" {print $1; exit}')"
  if [[ -z "$installed_model" ]]; then
    printf 'ERROR: frozen Ollama model is not installed: %s\n' "$model" >&2
    exit 2
  fi
  expected="$(printf '%s\n' \
    "TFG_SEMANTIC_SOURCE_CAMPAIGN=$source_campaign" \
    "TFG_SEMANTIC_MODEL=$model" \
    "TFG_SEMANTIC_CORPUS_MANIFEST=$corpus_manifest" \
    "TFG_SEMANTIC_EVALUATION_COMMIT=$commit" \
    "TFG_SEMANTIC_DEV_REPETITIONS=$repetitions" \
    "TFG_SEMANTIC_TIMEOUT_SECONDS=$timeout_seconds" \
    "TFG_SEMANTIC_MAX_P95_MS=$max_p95_ms")"
  mkdir -p "$state_root"
  if [[ -f "$env_file" ]]; then
    [[ "$(tr -d '\r' <"$env_file")" == "$expected" ]] || {
      printf 'ERROR: evaluation environment is immutable: %s\n' "$env_file" >&2
      exit 2
    }
    return
  fi
  temporary="$env_file.tmp.$$"
  printf '%s\n' "$expected" >"$temporary"
  chmod 0600 "$temporary"
  mv "$temporary" "$env_file"
}

case "$action" in
  install)
    require_tooling
    install_units
    printf '[PASS] Semantic evaluation unit materialized without starting it.\n'
    ;;
  start)
    validate
    install_runtime
    write_environment
    sudo systemctl reset-failed "$unit" 2>/dev/null || true
    sudo systemctl enable --now "$unit"
    printf '[PASS] Persistent semantic evaluation started: %s\n' "$unit"
    printf 'Monitor: %s/scripts/monitor_tfg_background_jobs.sh --campaign %s --watch 5\n' "$repo_root" "$campaign"
    ;;
  status)
    validate
    systemctl show "$unit" -p Id -p LoadState -p ActiveState -p SubState \
      -p MainPID -p NRestarts -p Result -p ControlGroup --no-pager || true
    [[ ! -s "$state_root/evaluation-controller.json" ]] || \
      jq '{campaign,status,ok,model,error,updated_at,finished_at}' \
        "$state_root/evaluation-controller.json"
    [[ ! -s "$state_root/release-controller.json" ]] || \
      jq '{campaign,status,ok,selected_model,error,runtime_activated,updated_at}' \
        "$state_root/release-controller.json"
    ;;
  logs)
    [[ -f "$state_root/evaluation-console.log" ]] || {
      printf 'ERROR: evaluation log not found: %s\n' "$state_root/evaluation-console.log" >&2
      exit 2
    }
    tail -n "${TFG_SEMANTIC_LOG_LINES:-120}" "$state_root/evaluation-console.log"
    ;;
  stop)
    sudo systemctl stop "$unit"
    printf 'Evaluation stop requested through systemd. Existing evidence was retained.\n'
    ;;
  verify)
    validate
    require_tooling
    tfg_verify_installed_systemd_unit_template \
      "$unit_source" "$unit_target" "$repo_root"
    if [[ ! -f "$ollama_target" ]] || ! cmp -s "$ollama_source" "$ollama_target"; then
      printf 'ERROR: installed Ollama semantic drop-in is missing or stale.\n' >&2
      exit 2
    fi
    printf '[PASS] Semantic evaluation service contract verified.\n'
    ;;
  *)
    printf 'Usage: %s {install|start|status|logs|stop|verify}\n' "$0" >&2
    exit 2
    ;;
esac
