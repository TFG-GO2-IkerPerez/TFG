#!/usr/bin/env bash

# Source the prepared local semantic contract before loading user overrides.
prepared_semantic_env="${TFG_PREPARED_SEMANTIC_ENV:-${repo_root:?repo_root is required}/var/semantic/local_model.env}"
if [[ -f "$prepared_semantic_env" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "$prepared_semantic_env"
  set +a
fi
