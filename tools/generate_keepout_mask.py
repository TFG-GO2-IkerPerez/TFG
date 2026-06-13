"""Genera la mascara keepout de Nav2 alineada con el mapa semantico.

Redundancia de seguridad a nivel navegacion (auditoria 2026-06-13):

- Todo lo que queda FUERA del geofence software (rectangulo del
  SafetySupervisor) se pinta como keepout. Asi el MISMO limite que aplica
  la capa HRI lo aplican tambien los costmaps de Nav2: un goal directo a
  /navigate_to_pose fuera del area segura (saltandose la capa HRI) lo
  rechaza Nav2 por si mismo. Es la redundancia que importa y no entra en
  conflicto con ninguna estacion ni standoff de inspeccion, todos dentro
  del geofence con margen mayor que el radio de inflacion.

Nota de diseno: se descarto un disco keepout sobre el centro del vertido.
Un disco mas pequeno que la tolerancia de goal de Nav2 (0.25 m) es inutil
(el planner alcanza el anillo de tolerancia justo fuera), y uno mayor
inflaba sobre el standoff de inspeccion (0.7 m) y rompia inspect_hazard_zone.
El obstaculo del vertido ya esta en el mundo y la inflacion lo penaliza.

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
    for row in range(height):
        # Fila 0 del PGM = borde superior = y maxima del mundo.
        y_m = origin[1] + (height - 1 - row + 0.5) * resolution
        for col in range(width):
            x_m = origin[0] + (col + 0.5) * resolution
            inside_geofence = (
                GEOFENCE_X[0] <= x_m <= GEOFENCE_X[1]
                and GEOFENCE_Y[0] <= y_m <= GEOFENCE_Y[1]
            )
            rows.append(FREE if inside_geofence else KEEPOUT)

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
