"""Genera la mascara keepout de Nav2 alineada con el mapa semantico.

Redundancia de seguridad a nivel navegacion (auditoria 2026-06-12):

- Todo lo que queda FUERA del geofence software (rectangulo del
  SafetySupervisor) se pinta como keepout: el mismo limite, aplicado
  tambien por los costmaps de Nav2.
- Un disco pequeno (r=0.18 m) sobre el centro del vertido peligroso
  (hazard_dump) se pinta keepout: zona que el geofence software NO
  cubre. Es deliberadamente menor que cualquier standoff de inspeccion
  (0.7 m), asi las acciones existentes no cambian, pero un goal directo
  al centro del vertido lo rechaza Nav2 aunque la capa HRI lo permita.

Uso:
    python tools/generate_keepout_mask.py
Escribe config/maps/tfg_semantic_demo_keepout.{pgm,yaml}. Determinista.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
MAP_YAML = REPO_ROOT / "config" / "maps" / "tfg_semantic_demo.yaml"
MAP_PGM = REPO_ROOT / "config" / "maps" / "tfg_semantic_demo.pgm"
OUT_PGM = REPO_ROOT / "config" / "maps" / "tfg_semantic_demo_keepout.pgm"
OUT_YAML = REPO_ROOT / "config" / "maps" / "tfg_semantic_demo_keepout.yaml"

# Debe coincidir con DEFAULT_GEOFENCE_POLYGON (safety_supervisor/policies.py).
GEOFENCE_X = (-2.7, 2.75)
GEOFENCE_Y = (-2.25, 2.85)
# Centro del vertido peligroso (config/maps/tfg_semantic_demo_metadata.json).
HAZARD_CENTER = (1.85, -1.35)
HAZARD_RADIUS_M = 0.18

FREE = 254
KEEPOUT = 0


def _read_pgm_header(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    tokens: list[bytes] = []
    i = 0
    while len(tokens) < 4 and i < len(data):
        if data[i : i + 1] == b"#":
            while i < len(data) and data[i : i + 1] != b"\n":
                i += 1
        elif data[i : i + 1].isspace():
            i += 1
        else:
            j = i
            while j < len(data) and not data[j : j + 1].isspace():
                j += 1
            tokens.append(data[i:j])
            i = j
    if tokens[0] != b"P5":
        raise ValueError(f"{path} no es PGM binario (P5)")
    return int(tokens[1]), int(tokens[2])


def generate() -> dict:
    map_meta = {}
    for line in MAP_YAML.read_text(encoding="utf-8").splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            map_meta[key.strip()] = value.strip()
    resolution = float(map_meta["resolution"])
    origin = [float(v) for v in map_meta["origin"].strip("[]").split(",")[:2]]
    width, height = _read_pgm_header(MAP_PGM)

    rows = bytearray()
    hazard_r2 = HAZARD_RADIUS_M * HAZARD_RADIUS_M
    for row in range(height):
        # Fila 0 del PGM = borde superior = y maxima del mundo.
        y_m = origin[1] + (height - 1 - row + 0.5) * resolution
        for col in range(width):
            x_m = origin[0] + (col + 0.5) * resolution
            inside_geofence = (
                GEOFENCE_X[0] <= x_m <= GEOFENCE_X[1]
                and GEOFENCE_Y[0] <= y_m <= GEOFENCE_Y[1]
            )
            dx = x_m - HAZARD_CENTER[0]
            dy = y_m - HAZARD_CENTER[1]
            in_hazard = (dx * dx + dy * dy) <= hazard_r2
            rows.append(KEEPOUT if (not inside_geofence or in_hazard) else FREE)

    header = f"P5\n# keepout mask TFG (generada por tools/generate_keepout_mask.py)\n{width} {height}\n255\n"
    OUT_PGM.write_bytes(header.encode("ascii") + bytes(rows))
    OUT_YAML.write_text(
        (
            f"image: {OUT_PGM.name}\n"
            "mode: trinary\n"
            f"resolution: {resolution}\n"
            f"origin: [{origin[0]:.3f}, {origin[1]:.3f}, 0.0]\n"
            "negate: 0\n"
            "occupied_thresh: 0.65\n"
            "free_thresh: 0.25\n"
        ),
        encoding="utf-8",
    )
    return {
        "width": width,
        "height": height,
        "resolution": resolution,
        "origin": origin,
        "pgm": str(OUT_PGM),
        "yaml": str(OUT_YAML),
    }


def world_to_pixel(
    x_m: float, y_m: float, *, origin: list[float], resolution: float, height: int
) -> tuple[int, int]:
    col = int((x_m - origin[0]) / resolution)
    row = height - 1 - int((y_m - origin[1]) / resolution)
    return col, row


if __name__ == "__main__":
    summary = generate()
    print(summary)
    sys.exit(0)
