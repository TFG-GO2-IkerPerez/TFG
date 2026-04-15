#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
compose_file="${repo_root}/compose/compose.yaml"
project_name="tfg-go2"

docker compose -f "$compose_file" down --remove-orphans

mapfile -t container_ids < <(docker ps -aq --filter "label=com.docker.compose.project=${project_name}")
if ((${#container_ids[@]} > 0)); then
  docker rm -f "${container_ids[@]}"
fi

mapfile -t network_ids < <(docker network ls -q --filter "label=com.docker.compose.project=${project_name}")
if ((${#network_ids[@]} > 0)); then
  docker network rm "${network_ids[@]}" >/dev/null 2>&1 || true
fi
