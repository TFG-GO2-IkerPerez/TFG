#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
output_file="$repo_root/var/go2_lab_safe/physical_stop_protocol_latest.md"

"$repo_root/scripts/prepare_go2_physical_stop_protocol.sh" >/dev/null

grep -Fq "NO habilita movimiento" "$output_file"
grep -Fq "publish_control" "$output_file"
grep -Fq "physical_stop_path_validated" "$output_file"

printf '[PASS] protocolo parada fisica Go2 preparado sin comandos al robot.\n'
