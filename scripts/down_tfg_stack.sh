#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
compose_file="${repo_root}/compose/compose.yaml"

docker compose -f "$compose_file" \
  --profile dev \
  --profile voice \
  --profile sim \
  --profile hw \
  --profile release \
  --profile hw-release \
  --profile asr-whisper \
  --profile asr-vosk \
  down --remove-orphans
