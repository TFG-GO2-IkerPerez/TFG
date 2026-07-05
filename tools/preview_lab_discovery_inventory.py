from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DISCOVERY_PATH = (
    REPO_ROOT
    / "ros2_ws"
    / "src"
    / "mocks"
    / "mock_hw"
    / "mock_hw"
    / "environment_discovery.py"
)


def _load_discovery_module():
    spec = importlib.util.spec_from_file_location(
        "tfg_environment_discovery", DISCOVERY_PATH
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"No se pudo cargar contrato discovery: {DISCOVERY_PATH}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", default="lab_discovery")
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--min-objects", type=int, default=None)
    parser.add_argument("--max-objects", type=int, default=None)
    args = parser.parse_args()

    if args.seed is not None:
        os.environ["TFG_DISCOVERY_SEED"] = str(args.seed)
    if args.min_objects is not None:
        os.environ["TFG_DISCOVERY_MIN_OBJECTS"] = str(args.min_objects)
    if args.max_objects is not None:
        os.environ["TFG_DISCOVERY_MAX_OBJECTS"] = str(args.max_objects)

    try:
        module = _load_discovery_module()
        payload = module.discovery_inventory_for_scenario(args.scenario)
    except Exception as exc:  # pragma: no cover - CLI guard
        print(f"[FAIL] No se pudo generar inventario discovery: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
