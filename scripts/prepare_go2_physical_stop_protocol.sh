#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
output_dir="$repo_root/var/go2_lab_safe"
output_file="$output_dir/physical_stop_protocol_latest.md"
open_file="no"

if [[ "${1:-}" == "--open" ]]; then
  open_file="yes"
elif [[ $# -gt 0 ]]; then
  echo "Uso: ./scripts/prepare_go2_physical_stop_protocol.sh [--open]" >&2
  exit 2
fi

"$repo_root/scripts/validate_go2_physical_stop_protocol.sh"
mkdir -p "$output_dir"

cat >"$output_file" <<'EOF'
# Checklist presencial: parada fisica Go2

Este documento NO habilita movimiento ni publica ROS.

## Antes de cualquier publisher real

- [ ] Supervisor presente.
- [ ] Go2 reservado para la prueba compartida.
- [ ] Area despejada y marcada de unos 3 x 3 m, con subzona central inicial.
- [ ] Parada fisica/vendor identificada y al alcance.
- [ ] Se demuestra la parada fisica/vendor sin movimiento enviado por software.
- [ ] Bag read-only activa mediante `./scripts/go2_lab_day.sh record-readonly`.
- [ ] Contrato Unitree exacto revisado con supervisores.

## Diferencia obligatoria

- `./scripts/go2_lab_day.sh stop` detiene procesos del host.
- El boton rojo de la UI aborta el flujo logico.
- Ninguno sustituye la parada fisica/vendor hasta homologar un adaptador real.

## Gate

Solo despues de evidencia presencial se registra:

```bash
./scripts/go2_lab_gate_evidence.sh record \
  --session "$TFG_GO2_GATE_SESSION" \
  --gate physical_stop_path_validated \
  --status PASS \
  --operator "$USER" \
  --witness "supervisor-presente" \
  --evidence "<ruta-evidencia>" \
  --note "Parada fisica/vendor revisada presencialmente."
```

Incluso entonces, `publish_control` sigue deshabilitado. El siguiente paso es
revisar e implementar un adaptador separado.
EOF

printf '[PASS] Checklist parada fisica generado: %s\n' "$output_file"

if [[ "$open_file" == "yes" ]]; then
  if command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$output_file" >/dev/null 2>&1 || true
  fi
fi
