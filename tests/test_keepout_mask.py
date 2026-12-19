"""La mascara keepout debe reflejar geofence + zona de vertido, sin mas."""

from __future__ import annotations

import importlib.util
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "generate_keepout_mask", REPO_ROOT / "tools" / "generate_keepout_mask.py"
)
gen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gen)


def _load_mask(tmp_path: Path) -> tuple[bytes, dict]:
    gen.OUT_PGM = tmp_path / "mask.pgm"
    gen.OUT_YAML = tmp_path / "mask.yaml"
    summary = gen.generate()
    data = gen.OUT_PGM.read_bytes()
    pixel_start = data.index(b"255\n") + 4
    return data[pixel_start:], summary


def _pixel(pixels: bytes, x: float, y: float, summary: dict) -> int:
    col, row = gen.world_to_pixel(
        x,
        y,
        origin=summary["origin"],
        resolution=summary["resolution"],
        height=summary["height"],
    )
    return pixels[row * summary["width"] + col]


def test_mask_matches_geofence_and_hazard(tmp_path: Path) -> None:
    pixels, summary = _load_mask(tmp_path)

    # Dentro del geofence => libre (estaciones y zona segura navegables).
    assert _pixel(pixels, 0.6, 0.6, summary) == gen.FREE  # zona segura
    assert _pixel(pixels, -1.4, -0.4, summary) == gen.FREE  # acceso seguro oeste
    assert _pixel(pixels, 1.0, 2.0, summary) == gen.FREE  # inspeccion
    assert (
        _pixel(pixels, 1.85, -1.35, summary) == gen.FREE
    )  # vertido: navegable, inflacion lo penaliza
    # Fuera del geofence => keepout (mismo limite que el SafetySupervisor).
    assert _pixel(pixels, 3.5, 0.0, summary) == gen.KEEPOUT
    assert _pixel(pixels, 0.0, 3.1, summary) == gen.KEEPOUT
    assert _pixel(pixels, -3.2, 0.0, summary) == gen.KEEPOUT


def test_committed_mask_is_up_to_date(tmp_path: Path) -> None:
    """La mascara versionada debe coincidir con la regenerada (determinismo)."""
    committed = REPO_ROOT / "config" / "maps" / "tfg_semantic_demo_keepout.pgm"
    assert committed.exists(), "Ejecuta tools/generate_keepout_mask.py y commitea"
    gen.OUT_PGM = tmp_path / "mask.pgm"
    gen.OUT_YAML = tmp_path / "mask.yaml"
    gen.generate()
    assert gen.OUT_PGM.read_bytes() == committed.read_bytes()
