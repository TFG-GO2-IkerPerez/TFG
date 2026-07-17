#!/usr/bin/env bash

# Source the prepared offline ASR contract before loading user overrides.
prepared_asr_env="${TFG_PREPARED_ASR_ENV:-${repo_root:?repo_root is required}/var/asr/faster_whisper_local.env}"
if [[ -f "$prepared_asr_env" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "$prepared_asr_env"
  set +a
fi
