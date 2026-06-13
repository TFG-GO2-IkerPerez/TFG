"""Preflight read-only del catalogo de topics WebRTC del Go2 (P1).

NO publica nada y NO se conecta al robot: valida el catalogo
(config/go2/webrtc_topics_catalog.yaml) y, opcionalmente, compara contra una
lista de topics ya observada (p. ej. la salida de `ros2 topic list`) para
informar de cuales de observacion estan presentes. Los topics de control se
listan solo como referencia y se exige que esten marcados no-publicables.

Uso como modulo (testeable offline) o como CLI:
    python tools/go2_webrtc_preflight.py [--available topics.txt]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Iterable


def _repo_root() -> Path:
    current = Path(__file__).resolve()
    for parent in current.parents:
        if (parent / "config" / "go2" / "webrtc_topics_catalog.yaml").exists():
            return parent
    return Path.cwd()


DEFAULT_CATALOG = _repo_root() / "config" / "go2" / "webrtc_topics_catalog.yaml"


def load_catalog(path: Path | None = None) -> dict[str, object]:
    import yaml

    catalog_path = path or DEFAULT_CATALOG
    data = yaml.safe_load(catalog_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Catalogo WebRTC invalido: no es un mapping.")
    return data


def validate_catalog(catalog: dict[str, object]) -> list[str]:
    """Devuelve una lista de problemas; vacia si el catalogo es coherente."""
    problems: list[str] = []
    read_only = catalog.get("read_only_topics", [])
    control = catalog.get("control_topics", [])
    if not isinstance(read_only, list) or not read_only:
        problems.append("read_only_topics vacio o invalido.")
    if not isinstance(control, list) or not control:
        problems.append("control_topics vacio o invalido.")

    names: list[str] = []
    for entry in read_only if isinstance(read_only, list) else []:
        if not isinstance(entry, dict) or "topic" not in entry:
            problems.append(f"Entrada read_only sin 'topic': {entry!r}")
            continue
        names.append(str(entry["topic"]))

    for entry in control if isinstance(control, list) else []:
        if not isinstance(entry, dict) or "topic" not in entry:
            problems.append(f"Entrada control sin 'topic': {entry!r}")
            continue
        names.append(str(entry["topic"]))
        # Todo topic de control DEBE estar marcado no-publicable.
        if entry.get("do_not_publish_directly") is not True:
            problems.append(
                f"Topic de control {entry['topic']} sin do_not_publish_directly: true"
            )

    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        problems.append(f"Topics duplicados en el catalogo: {duplicates}")
    return problems


def run_preflight(
    catalog: dict[str, object],
    available_topics: Iterable[str] | None = None,
) -> dict[str, object]:
    """Informe read-only. Si `available_topics` se aporta, marca presencia."""
    problems = validate_catalog(catalog)
    available = set(available_topics or [])
    read_only = [
        str(e["topic"])
        for e in catalog.get("read_only_topics", [])
        if isinstance(e, dict) and "topic" in e
    ]
    control = [
        str(e["topic"])
        for e in catalog.get("control_topics", [])
        if isinstance(e, dict) and "topic" in e
    ]
    present = sorted(t for t in read_only if t in available) if available else []
    missing = sorted(t for t in read_only if t not in available) if available else []
    return {
        "catalog_version": catalog.get("version", "unknown"),
        "valid": not problems,
        "problems": problems,
        "read_only_count": len(read_only),
        "control_count": len(control),
        "control_publish_policy": "only_via_bridge_envelope",
        "observation_topics_present": present,
        "observation_topics_missing": missing,
        "checked_against_live_topics": bool(available),
    }


def _read_available(path: str | None) -> list[str] | None:
    if not path:
        return None
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Preflight read-only topics Go2 WebRTC"
    )
    parser.add_argument(
        "--available",
        help="Fichero con la lista de topics observados (p. ej. ros2 topic list).",
    )
    parser.add_argument("--catalog", help="Ruta alternativa al catalogo YAML.")
    args = parser.parse_args(argv)
    catalog = load_catalog(Path(args.catalog) if args.catalog else None)
    report = run_preflight(catalog, _read_available(args.available))
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    sys.exit(main())
