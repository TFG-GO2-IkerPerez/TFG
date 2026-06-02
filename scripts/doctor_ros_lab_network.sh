#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
output_dir="$repo_root/var/host_audit/latest"
mkdir -p "$output_dir"

# shellcheck disable=SC1091
source "$repo_root/scripts/source_ros_lab_env.sh"

status="PASS"
checks_file="$(mktemp)"
trap 'rm -f "$checks_file"' EXIT

append_check() {
  local level="$1"
  local name="$2"
  local detail="$3"
  python3 - <<'PY' "$checks_file" "$level" "$name" "$detail"
import json
import pathlib
import sys

path = pathlib.Path(sys.argv[1])
records = json.loads(path.read_text(encoding="utf-8")) if path.exists() and path.stat().st_size else []
records.append({"name": sys.argv[3], "status": sys.argv[2], "detail": sys.argv[4]})
path.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
PY
  if [[ "$level" == "FAIL" ]]; then
    status="FAIL"
  elif [[ "$level" == "WARN" && "$status" != "FAIL" ]]; then
    status="WARN"
  fi
}

append_check "PASS" "env:RMW_IMPLEMENTATION" "${RMW_IMPLEMENTATION:-}"
append_check "PASS" "env:ROS_DOMAIN_ID" "${ROS_DOMAIN_ID:-}"

if [[ "${ROS_LOCALHOST_ONLY:-}" == "1" ]]; then
  append_check "FAIL" "env:ROS_LOCALHOST_ONLY" "1 bloquea red real"
else
  append_check "PASS" "env:ROS_LOCALHOST_ONLY" "desactivado"
fi

if [[ -n "${CYCLONEDDS_URI:-}" ]]; then
  cyclonedds_path="${CYCLONEDDS_URI#file://}"
  if [[ -f "$cyclonedds_path" ]]; then
    append_check "PASS" "env:CYCLONEDDS_URI" "$CYCLONEDDS_URI"
    iface="$(python3 - <<'PY' "$cyclonedds_path"
from pathlib import Path
import sys
import xml.etree.ElementTree as ET
ns = {"c": "https://cdds.io/config"}
root = ET.parse(Path(sys.argv[1])).getroot()
node = root.find(".//c:NetworkInterface", ns)
print(node.attrib.get("name", "") if node is not None else "")
PY
)"
    if [[ -n "$iface" && -d "/sys/class/net/$iface" ]]; then
      append_check "PASS" "network:interface" "$iface"
    else
      append_check "FAIL" "network:interface" "${iface:-no definida}"
    fi
  else
    append_check "FAIL" "env:CYCLONEDDS_URI" "No existe: $cyclonedds_path"
  fi
else
  append_check "WARN" "env:CYCLONEDDS_URI" "Vacio; descubrimiento DDS no fijado a interfaz."
fi

default_route="$(ip route show default 2>/dev/null | sed -n '1p')"
if [[ -n "$default_route" ]]; then
  append_check "PASS" "network:default_route" "$default_route"
else
  append_check "WARN" "network:default_route" "Sin ruta por defecto."
fi

if command -v ufw >/dev/null 2>&1; then
  ufw_status="$(ufw status 2>/dev/null | sed -n '1p' || true)"
  append_check "PASS" "network:ufw" "${ufw_status:-desconocido}"
fi

if command -v ros2 >/dev/null 2>&1; then
  append_check "PASS" "command:ros2" "$(command -v ros2)"
else
  append_check "FAIL" "command:ros2" "No esta en PATH."
fi

summary_json="$output_dir/ros_lab_network_summary.json"
summary_txt="$output_dir/ros_lab_network_summary.txt"

python3 - <<'PY' "$checks_file" "$summary_json" "$summary_txt" "$status"
import json
import pathlib
import sys

checks = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
report = {"overall_status": sys.argv[4], "profile": "ros_lab_network", "checks": checks}
pathlib.Path(sys.argv[2]).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
pathlib.Path(sys.argv[3]).write_text("\n".join(f"[{c['status']}] {c['name']}: {c['detail']}" for c in checks) + "\n", encoding="utf-8")
print(json.dumps(report, ensure_ascii=False, indent=2))
PY

[[ "$status" != "FAIL" ]]
