#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
output_dir="$repo_root/var/go2_lab_safe"
checklist="$output_dir/lab_checklist_latest.md"
open_folder="no"

usage() {
  cat <<'EOF'
Uso:
  ./scripts/prepare_go2_lab_safe_assets.sh [--open]

Prepara artefactos locales para la primera sesion Go2 real:
- marcadores ArUco 23, 32 y 40;
- checklist de pruebas seguras;
- referencia a config/lab/go2_lab_micro_area.yaml.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --open)
      open_folder="yes"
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

mkdir -p "$output_dir"
"$repo_root/scripts/generate_lab_markers.sh" --output "$repo_root/var/lab_markers"

cat >"$checklist" <<EOF
# Checklist laboratorio Go2 seguro

Fecha: $(date '+%Y-%m-%d %H:%M:%S')

## Perfil activo inicial

- Usar: HARDWARE_SAFE_LAB
- No activar movimiento real.
- No ejecutar Nav2 real.
- No mover brazo D1 real.
- Usar CycloneDDS.

## Zona fisica

- Marcar zona aproximada: 3.0 m x 3.0 m, con subzona central inicial de 1.2 m x 1.2 m.
- Robot centrado y quieto.
- Persona lista para intervenir fisicamente.
- Supervisor informado de que el primer modo bloquea movimiento.

## Marcadores preparados

- var/lab_markers/aruco_23_tfg-23_inspeccion.png
- var/lab_markers/aruco_32_tfg-32_checkpoint.png
- var/lab_markers/aruco_40_tfg-40_riesgo.png

## Comandos que deben ejecutarse o responder sin mover

- robot, estado
- robot, saca una foto
- robot, captura camara externa
- robot para
- robot, aborta emergencia a zona segura

## Comandos que deben reconocerse pero bloquearse

- robot, avanza 20 centimetros
- robot, retrocede diez centimetros
- robot, gira izquierda 15 grados
- robot, ve al punto 32
- robot, busca el punto amarillo
- robot, prepara brazo

## Lanzamiento

\`\`\`bash
cd ~/TFG/TFG
./scripts/go2_lab_day.sh prepare
./scripts/go2_lab_day.sh preflight --interface enp2s0
./scripts/go2_lab_day.sh static-readiness --interface enp2s0
./scripts/go2_lab_day.sh voice --interface enp2s0 --backend whisper
./scripts/go2_lab_day.sh stop
\`\`\`

Atajo si el robot ya esta conectado y quieres una sesion guiada completa:

\`\`\`bash
./scripts/go2_lab_day.sh session --interface enp2s0 --backend whisper
\`\`\`

## Referencias

- config/lab/go2_lab_micro_area.yaml
- docs/usuario/20_Go2_laboratorio_seguro_sin_mapa.md
- docs/usuario/21_Contratos_mocks_y_robot_real.md
- http://127.0.0.1:8000/api/lab-plan
- http://127.0.0.1:8000/api/lab-session-checklist
- http://127.0.0.1:8000/api/lab-day-brief
- http://127.0.0.1:8000/api/lab-voice-cheatsheet
EOF

echo "[PASS] Assets de laboratorio preparados."
echo "Marcadores: $repo_root/var/lab_markers"
echo "Checklist:  $checklist"
echo "Plan:       $repo_root/config/lab/go2_lab_micro_area.yaml"

if [[ "$open_folder" == "yes" ]]; then
  xdg-open "$output_dir" >/dev/null 2>&1 || true
  xdg-open "$repo_root/var/lab_markers" >/dev/null 2>&1 || true
fi
