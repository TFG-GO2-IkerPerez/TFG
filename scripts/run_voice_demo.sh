#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
base_url="http://127.0.0.1:8000"
campaign=""
backend="mock"
open_browser="1"

usage() {
  cat <<'EOF'
Uso:
  bash ./scripts/run_voice_demo.sh [--base-url URL] [--campaign NOMBRE] [--backend mock|whisper|openai] [--no-browser]

Levanta el stack de demo, ejecuta la campania de voz/simulacion y deja
evidencia en var/mock_reports/latest.json. Usa mock para demo garantizada,
whisper para micro local y openai para transcripcion cloud.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --base-url)
      base_url="${2:?Falta URL}"
      shift 2
      ;;
    --campaign)
      campaign="${2:?Falta campania}"
      shift 2
      ;;
    --backend)
      backend="${2:?Falta backend}"
      shift 2
      ;;
    --no-browser)
      open_browser="0"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Argumento no reconocido: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [[ -z "$campaign" ]]; then
  if [[ "$backend" == "mock" ]]; then
    campaign="voice_simulation_audio_demo"
  else
    campaign="voice_visual_demo_text"
  fi
fi

printf '\n[TFG] Demo visual de voz + simulacion\n'
printf '[TFG] Repo: %s\n' "$repo_root"
printf '[TFG] Backend de voz: %s\n' "$backend"
printf '[TFG] Campania: %s\n\n' "$campaign"

bash "$repo_root/scripts/run_mock_stack.sh" --backend "$backend"

printf '\n[TFG] Ejecutando campania de demo...\n'
bash "$repo_root/scripts/run_mock_scenarios.sh" --base-url "$base_url" --campaign "$campaign"

printf '\n[PASS] Demo lista\n'
printf 'Pantalla visual: %s/demo\n' "$base_url"
printf 'Backend de voz: %s\n' "$backend"
printf 'Gateway: %s\n' "$base_url"
printf 'Contrato: %s/api/action-contract\n' "$base_url"
printf 'Actividad: %s/api/activity/recent\n' "$base_url"
printf 'Reporte: %s/var/mock_reports/latest.json\n' "$repo_root"
printf 'Parar stack: ./scripts/down_tfg_stack.sh\n'

if [[ "$open_browser" == "1" ]]; then
  if command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$base_url/demo" >/dev/null 2>&1 || true
  fi
fi
