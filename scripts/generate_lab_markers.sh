#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
output_dir="${TFG_LAB_MARKER_DIR:-$repo_root/var/lab_markers}"
marker_size_px="${TFG_LAB_MARKER_SIZE_PX:-900}"
open_folder="no"
ids=(23 32 40)

usage() {
  cat <<'EOF'
Uso:
  ./scripts/generate_lab_markers.sh [--output DIR] [--size PX] [--open] [ID...]

Genera marcadores ArUco fisicos para la primera sesion de laboratorio Go2.
Por defecto crea IDs 23, 32 y 40 en var/lab_markers/.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --output)
      output_dir="${2:?Falta DIR}"
      shift 2
      ;;
    --size)
      marker_size_px="${2:?Falta PX}"
      shift 2
      ;;
    --open)
      open_folder="yes"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      ids=("$@")
      break
      ;;
  esac
done

mkdir -p "$output_dir"

python3 - "$output_dir" "$marker_size_px" "${ids[@]}" <<'PY'
from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np


def get_dictionary():
    aruco = cv2.aruco
    if hasattr(aruco, "getPredefinedDictionary"):
        return aruco.getPredefinedDictionary(aruco.DICT_4X4_50)
    return aruco.Dictionary_get(aruco.DICT_4X4_50)


def draw_marker(dictionary, marker_id: int, size_px: int) -> np.ndarray:
    aruco = cv2.aruco
    if hasattr(aruco, "generateImageMarker"):
        return aruco.generateImageMarker(dictionary, marker_id, size_px)
    marker = np.zeros((size_px, size_px), dtype=np.uint8)
    aruco.drawMarker(dictionary, marker_id, size_px, marker, 1)
    return marker


def label_for(marker_id: int) -> str:
    return {
        23: "TFG-23 INSPECCION",
        32: "TFG-32 CHECKPOINT",
        40: "TFG-40 RIESGO",
    }.get(marker_id, f"TFG-{marker_id}")


def main() -> int:
    output = Path(sys.argv[1]).expanduser().resolve()
    size_px = int(sys.argv[2])
    marker_ids = [int(value) for value in sys.argv[3:]]
    dictionary = get_dictionary()

    readme_lines = [
        "Marcadores ArUco laboratorio Go2",
        "",
        "Uso recomendado:",
        "- imprimir cada PNG grande en papel mate;",
        "- colocarlo vertical y estable;",
        "- no pedir aproximacion autonoma hasta validar camara, TF y mapa;",
        "- usar primero deteccion, snapshot y rosbag.",
        "",
    ]

    for marker_id in marker_ids:
        marker = draw_marker(dictionary, marker_id, size_px)
        margin = max(70, size_px // 10)
        label_h = max(120, size_px // 7)
        canvas = np.full(
            (size_px + margin * 2 + label_h, size_px + margin * 2),
            255,
            dtype=np.uint8,
        )
        canvas[margin : margin + size_px, margin : margin + size_px] = marker
        text = label_for(marker_id)
        cv2.putText(
            canvas,
            text,
            (margin, size_px + margin + label_h // 2),
            cv2.FONT_HERSHEY_SIMPLEX,
            max(1.4, size_px / 520),
            0,
            max(3, size_px // 220),
            cv2.LINE_AA,
        )
        path = output / f"aruco_{marker_id}_{text.lower().replace(' ', '_')}.png"
        if not cv2.imwrite(str(path), canvas):
            raise RuntimeError(f"No se pudo escribir {path}")
        readme_lines.append(f"- ID {marker_id}: {text} -> {path.name}")

    (output / "README_USO.txt").write_text("\n".join(readme_lines) + "\n", encoding="utf-8")
    print(f"[PASS] Marcadores generados en: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
PY

if [[ "$open_folder" == "yes" ]]; then
  xdg-open "$output_dir" >/dev/null 2>&1 || true
fi
