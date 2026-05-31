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
xmllint --noout "$repo_root/config/gazebo/tfg_semantic_lab.world"
test -s "$tmp_dir/maps/tfg_semantic_demo.pgm"
test -s "$tmp_dir/maps/tfg_semantic_demo.yaml"
test -s "$tmp_dir/maps/tfg_semantic_demo_metadata.json"

METADATA="$tmp_dir/maps/tfg_semantic_demo_metadata.json" SDF="$tmp_dir/tfg_demo_stations.sdf" python3 - <<'PY'
import json
import os
from pathlib import Path
from xml.etree import ElementTree as ET

metadata = json.loads(Path(os.environ["METADATA"]).read_text(encoding="utf-8"))
stations = metadata.get("stations", {})
obstacles = metadata.get("obstacles", [])
interactables = metadata.get("interactable_objects", {})
tree = ET.parse(os.environ["SDF"])
links = {
    link.attrib["name"]
    for link in tree.findall("./model/link")
}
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
required_boundaries = {"boundary_north", "boundary_south", "boundary_east", "boundary_west"}
if required_boundaries - links:
    raise SystemExit("[FAIL] El escenario no contiene el perimetro fisico del geofence.")
required_interactables = {"bottle_green", "ball_orange", "box_blue", "button_red"}
missing_interactables = sorted(required_interactables - set(interactables))
if missing_interactables:
    raise SystemExit(f"[FAIL] Faltan objetos interactuables: {missing_interactables}")
required_links = {f"interactable_{name}" for name in required_interactables}
if required_links - links:
    raise SystemExit("[FAIL] Faltan links fisicos para objetos interactuables.")
if tree.findall(".//mesh"):
    raise SystemExit("[FAIL] El mundo introduce meshes externas no portables.")
print(
    f"[PASS] Mundo con {len(stations)} estaciones, {len(obstacles)} obstaculos, "
    f"{len(interactables)} objetos SDF locales y perimetro fisico alineado con geofence."
)
PY

echo "[PASS] SDF y mapa semantico generables sin GUI."
