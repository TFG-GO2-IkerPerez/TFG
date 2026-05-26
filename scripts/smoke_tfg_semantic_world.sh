#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
tmp_dir="$(mktemp -d)"
trap 'rm -rf "$tmp_dir"' EXIT

echo "[TFG] Smoke generador de mundo semantico"
python3 "$repo_root/tools/sim_world_generator.py" \
  --sdf "$tmp_dir/tfg_demo_stations.sdf" \
  --map-dir "$tmp_dir/maps" >/tmp/tfg_world_generator.log

xmllint --noout "$tmp_dir/tfg_demo_stations.sdf"
test -s "$tmp_dir/maps/tfg_semantic_demo.pgm"
test -s "$tmp_dir/maps/tfg_semantic_demo.yaml"
test -s "$tmp_dir/maps/tfg_semantic_demo_metadata.json"

METADATA="$tmp_dir/maps/tfg_semantic_demo_metadata.json" python3 - <<'PY'
import json
import os
from pathlib import Path

metadata = json.loads(Path(os.environ["METADATA"]).read_text(encoding="utf-8"))
stations = metadata.get("stations", {})
obstacles = metadata.get("obstacles", [])
required = {
    "safe_zone",
    "inspection_station",
    "charging_station",
    "pickup_station",
    "hazard_dump",
    "obstacle_labyrinth",
    "checkpoint_32",
    "yellow_target",
}
missing = sorted(required - set(stations))
if missing:
    raise SystemExit(f"[FAIL] Faltan estaciones semanticas: {missing}")
if len(obstacles) < 7:
    raise SystemExit("[FAIL] El escenario no contiene suficientes obstaculos.")
print(f"[PASS] Mundo con {len(stations)} estaciones y {len(obstacles)} obstaculos.")
PY

echo "[PASS] SDF y mapa semantico generables sin GUI."
