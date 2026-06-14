"""Validador del catalogo cerrado de gestos del Go2 (config/go2/gesture_catalog.yaml).

NO conecta ni publica nada: valida la estructura del catalogo y su COHERENCIA con
config/go2/action_allowlist.yaml, de modo que ambos no puedan divergir (un gesto
"safe" jamas puede estar en hard_blocked; un "blocked" debe estarlo). Util como
referencia HRI de "que puede expresar el robot" y como guarda offline.

Uso como modulo (testeable) o como CLI:
    python tools/go2_gesture_catalog.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

VALID_SAFETY_CLASSES = {"safe", "blocked"}


def _repo_root() -> Path:
    current = Path(__file__).resolve()
    for parent in current.parents:
        if (parent / "config" / "go2" / "gesture_catalog.yaml").exists():
            return parent
    return Path.cwd()


DEFAULT_CATALOG = _repo_root() / "config" / "go2" / "gesture_catalog.yaml"
DEFAULT_ALLOWLIST = _repo_root() / "config" / "go2" / "action_allowlist.yaml"


def _load_yaml(path: Path) -> dict[str, object]:
    import yaml

    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"YAML invalido (no es un mapping): {path}")
    return data


def load_catalog(path: Path | None = None) -> dict[str, object]:
    return _load_yaml(path or DEFAULT_CATALOG)


def load_allowlist(path: Path | None = None) -> dict[str, object]:
    return _load_yaml(path or DEFAULT_ALLOWLIST)


def _gestures(catalog: dict[str, object]) -> list[dict[str, object]]:
    gestures = catalog.get("gestures", [])
    return (
        [g for g in gestures if isinstance(g, dict)]
        if isinstance(gestures, list)
        else []
    )


def validate_catalog(catalog: dict[str, object]) -> list[str]:
    """Valida la estructura del catalogo (sin tocar el allowlist)."""
    problems: list[str] = []
    gestures = catalog.get("gestures", [])
    if not isinstance(gestures, list) or not gestures:
        return ["gestures vacio o invalido."]

    names: list[str] = []
    api_names: list[str] = []
    for g in gestures:
        if not isinstance(g, dict):
            problems.append(f"Gesto no es un mapping: {g!r}")
            continue
        name = g.get("name")
        api_name = g.get("api_name")
        cls = g.get("safety_class")
        if not isinstance(name, str) or not name:
            problems.append(f"Gesto sin 'name': {g!r}")
            continue
        names.append(name)
        if not isinstance(api_name, str) or not api_name:
            problems.append(f"Gesto {name} sin 'api_name'.")
        else:
            api_names.append(api_name)
        if cls not in VALID_SAFETY_CLASSES:
            problems.append(f"Gesto {name} con safety_class invalido: {cls!r}")
        if g.get("do_not_publish_directly") is not True:
            problems.append(f"Gesto {name} sin do_not_publish_directly: true")
        if not isinstance(g.get("requires_confirmation"), bool):
            problems.append(f"Gesto {name} sin requires_confirmation booleano.")
        if cls == "safe" and not isinstance(g.get("api_id"), int):
            problems.append(f"Gesto safe {name} sin api_id entero (pinneado).")

    for label, values in (("name", names), ("api_name", api_names)):
        dups = sorted({v for v in values if values.count(v) > 1})
        if dups:
            problems.append(f"Gestos con {label} duplicado: {dups}")
    return problems


def cross_check_with_allowlist(
    catalog: dict[str, object], allowlist: dict[str, object]
) -> list[str]:
    """Verifica que el catalogo de gestos no contradice al action_allowlist."""
    problems: list[str] = []
    hard_blocked = {str(x) for x in allowlist.get("hard_blocked", [])}
    allowed_union: set[str] = set()
    profiles = allowlist.get("profiles", {})
    if isinstance(profiles, dict):
        for prof in profiles.values():
            if isinstance(prof, dict):
                allowed_union |= {str(x) for x in prof.get("allow", [])}

    for g in _gestures(catalog):
        api_name = str(g.get("api_name", ""))
        cls = g.get("safety_class")
        if cls == "safe":
            if api_name in hard_blocked:
                problems.append(
                    f"INCOHERENCIA: gesto safe {g.get('name')} ({api_name}) esta en "
                    "hard_blocked del allowlist."
                )
            if api_name not in allowed_union:
                problems.append(
                    f"Gesto safe {g.get('name')} ({api_name}) no esta en el allow de "
                    "ningun perfil del allowlist."
                )
        elif cls == "blocked":
            if api_name not in hard_blocked:
                problems.append(
                    f"Gesto blocked {g.get('name')} ({api_name}) no figura en "
                    "hard_blocked del allowlist."
                )
    return problems


def safe_gestures(catalog: dict[str, object]) -> list[str]:
    return [
        str(g["name"])
        for g in _gestures(catalog)
        if g.get("safety_class") == "safe" and "name" in g
    ]


def blocked_gestures(catalog: dict[str, object]) -> list[str]:
    return [
        str(g["name"])
        for g in _gestures(catalog)
        if g.get("safety_class") == "blocked" and "name" in g
    ]


def main(argv: list[str] | None = None) -> int:
    catalog = load_catalog()
    allowlist = load_allowlist()
    problems = validate_catalog(catalog) + cross_check_with_allowlist(
        catalog, allowlist
    )
    report = {
        "catalog_version": catalog.get("version", "unknown"),
        "valid": not problems,
        "problems": problems,
        "safe_gestures": safe_gestures(catalog),
        "blocked_gestures": blocked_gestures(catalog),
        "control_publish_policy": "only_via_bridge_envelope",
    }
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    sys.exit(main())
