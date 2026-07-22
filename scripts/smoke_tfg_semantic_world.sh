#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
tmp_dir="$(mktemp -d)"
trap 'rm -rf "$tmp_dir"' EXIT

echo "[TFG] Smoke generador de mundo semantico"
python3 "$repo_root/tools/sim_world_generator.py" --list-scenarios \
  >"$tmp_dir/scenarios.json"

for scenario in lab_basic lab_semantic lab_obstacles lab_interaction lab_discovery lab_office lab_stress; do
  scenario_dir="$tmp_dir/$scenario"
  mkdir -p "$scenario_dir"
  python3 "$repo_root/tools/sim_world_generator.py" \
    --scenario "$scenario" \
    --sdf "$scenario_dir/tfg_demo_stations.sdf" \
    --objects-dir "$scenario_dir/objects" \
    --map-dir "$scenario_dir/maps" >>"$tmp_dir/tfg_world_generator.log"
  xmllint --noout "$scenario_dir/tfg_demo_stations.sdf"
  test -s "$scenario_dir/maps/tfg_semantic_demo.pgm"
  test -s "$scenario_dir/maps/tfg_semantic_demo.yaml"
  test -s "$scenario_dir/maps/tfg_semantic_demo_metadata.json"
done

xmllint --noout "$repo_root/config/gazebo/tfg_semantic_lab.world"
python3 "$repo_root/tools/render_semantic_map_preview.py" \
  --scenario lab_interaction \
  --output "$tmp_dir/lab_interaction/tfg_semantic_map_preview.svg" \
  >>"$tmp_dir/tfg_world_generator.log"
test -s "$tmp_dir/lab_interaction/tfg_semantic_map_preview.svg"

METADATA="$tmp_dir/lab_semantic/maps/tfg_semantic_demo_metadata.json" SDF="$tmp_dir/lab_semantic/tfg_demo_stations.sdf" OBJECTS_DIR="$tmp_dir/lab_semantic/objects" python3 - <<'PY'
import json
import os
from pathlib import Path
from xml.etree import ElementTree as ET

metadata = json.loads(Path(os.environ["METADATA"]).read_text(encoding="utf-8"))
if metadata.get("scenario") != "lab_semantic":
    raise SystemExit("[FAIL] El escenario por defecto del smoke no es lab_semantic.")
stations = metadata.get("stations", {})
obstacles = metadata.get("obstacles", [])
interactables = metadata.get("interactable_objects", {})
tree = ET.parse(os.environ["SDF"])
objects_dir = Path(os.environ["OBJECTS_DIR"])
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
if [item.get("short_label") for item in obstacles] != ["RECOVERY"]:
    raise SystemExit(
        "[FAIL] lab_semantic debe conservar solo el obstaculo periferico RECOVERY."
    )
required_boundaries = {"boundary_north", "boundary_south", "boundary_east", "boundary_west"}
if required_boundaries - links:
    raise SystemExit("[FAIL] El escenario no contiene el perimetro fisico del geofence.")
required_interactables = {"bottle_green", "ball_orange", "box_blue", "button_red"}
missing_interactables = sorted(required_interactables - set(interactables))
if missing_interactables:
    raise SystemExit(f"[FAIL] Faltan objetos interactuables: {missing_interactables}")
for name in required_interactables:
    object_sdf = objects_dir / f"tfg_object_{name}.sdf"
    if not object_sdf.is_file():
        raise SystemExit(f"[FAIL] Falta SDF movil para {name}.")
    object_tree = ET.parse(object_sdf)
    if object_tree.find(f"./model/link[@name='interactable_{name}']") is None:
        raise SystemExit(f"[FAIL] Falta link fisico independiente para {name}.")
if tree.findall(".//mesh"):
    raise SystemExit("[FAIL] El mundo introduce meshes externas no portables.")
print(
    f"[PASS] Mundo abierto con {len(stations)} estaciones, {len(obstacles)} obstaculo, "
    f"{len(interactables)} objetos SDF locales y perimetro fisico alineado con geofence."
)
PY

SCENARIOS_JSON="$tmp_dir/scenarios.json" python3 - <<'PY'
import json
import os
from pathlib import Path

scenarios = json.loads(Path(os.environ["SCENARIOS_JSON"]).read_text(encoding="utf-8"))
required = {
    "lab_basic",
    "lab_semantic",
    "lab_obstacles",
    "lab_interaction",
    "lab_discovery",
    "lab_office",
    "lab_stress",
}
missing = sorted(required - set(scenarios))
if missing:
    raise SystemExit(f"[FAIL] Faltan escenarios versionados: {missing}")
print(f"[PASS] Escenarios versionados: {', '.join(sorted(required))}")
PY

SCENARIO_ROOT="$tmp_dir" python3 - <<'PY'
import json
import os
from pathlib import Path

root = Path(os.environ["SCENARIO_ROOT"])


def metadata(name: str) -> dict[str, object]:
    return json.loads(
        (root / name / "maps" / "tfg_semantic_demo_metadata.json").read_text(
            encoding="utf-8"
        )
    )


basic = metadata("lab_basic")
semantic = metadata("lab_semantic")
obstacles = metadata("lab_obstacles")
interaction = metadata("lab_interaction")
discovery = metadata("lab_discovery")
office = metadata("lab_office")
stress = metadata("lab_stress")

if len(basic["stations"]) >= len(semantic["stations"]):
    raise SystemExit("[FAIL] lab_basic no reduce estaciones respecto a lab_semantic.")
if len(obstacles["obstacles"]) < 5:
    raise SystemExit("[FAIL] lab_obstacles no contiene circuito suficiente.")
if set(interaction["interactable_objects"]) != {
    "bottle_green",
    "ball_orange",
    "box_blue",
    "button_red",
}:
    raise SystemExit("[FAIL] lab_interaction no expone todos los objetos portables.")
if discovery["scenario_definition"].get("physical_boundary") is not True:
    raise SystemExit(
        "[FAIL] lab_discovery necesita perimetro fisico alineado con el mapa AMCL."
    )
if discovery["obstacles"]:
    raise SystemExit("[FAIL] lab_discovery debe empezar sin obstaculos estaticos.")
if len(discovery["interactable_objects"]) < 4:
    raise SystemExit("[FAIL] lab_discovery debe generar varios objetos descubiertos.")
if {
    item.get("object_class")
    for item in discovery["interactable_objects"].values()
} < {"ball", "bottle", "box", "button"}:
    raise SystemExit("[FAIL] lab_discovery debe cubrir pelota, botella, caja y boton.")
if not all(
    bool(item.get("discovery", {}).get("requires_perception"))
    for item in discovery["interactable_objects"].values()
):
    raise SystemExit("[FAIL] lab_discovery debe marcar objetos como descubribles.")
office_obstacles = {item.get("short_label") for item in office["obstacles"]}
if office_obstacles != {
    "OF-MESA1",
    "OF-MESA2",
    "OF-MESA3",
    "OF-ARM",
    "OF-ARM2",
    "OF-PANEL",
    "OF-PNL2",
}:
    raise SystemExit("[FAIL] lab_office no conserva el mobiliario canonico.")
if set(office["interactable_objects"]) != {
    "bottle_green",
    "ball_orange",
    "box_blue",
    "button_red",
}:
    raise SystemExit("[FAIL] lab_office no expone los objetos HRI estables.")
if len(stress["obstacles"]) < len(semantic["obstacles"]):
    raise SystemExit("[FAIL] lab_stress pierde obstaculos del escenario completo.")
print("[PASS] Composicion diferenciada de los siete escenarios validada.")
PY

grep -q -- '--scenario lab_basic|lab_semantic|lab_obstacles|lab_interaction|lab_discovery|lab_office|lab_stress' \
  "$repo_root/scripts/run_voice_nav2_demo.sh"
grep -q 'scenario:="\$scenario"' "$repo_root/scripts/run_voice_nav2_demo.sh"
grep -q '"scenario"' \
  "$repo_root/ros2_ws/src/bringup/robot_bringup/launch/voice_nav2_sim_demo.launch.py"
grep -q 'scenario_visual_catalog' \
  "$repo_root/ros2_ws/src/mocks/mock_hw/mock_hw/turtlebot_sim_adapter.py"
echo "[PASS] Selector de escenario cableado en launcher, launch ROS y adaptador RViz."
echo "[PASS] Preview SVG filtrado por escenario generado sin GUI."

echo "[PASS] SDF y mapa semantico generables sin GUI."
