#!/usr/bin/env bash
# Gate de importacion/conversion entre el venv YOLO26 y cv_bridge de ROS Humble.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
venv_dir="${TFG_YOLO26_VENV:-$repo_root/.deps/perception-venv}"

if [[ ! -x "$venv_dir/bin/python" ]]; then
  printf '[FAIL] venv YOLO26 no preparado: %s\n' "$venv_dir" >&2
  exit 2
fi

if [[ ! -f /opt/ros/humble/setup.bash ]]; then
  printf '[FAIL] ROS 2 Humble no esta instalado en /opt/ros/humble.\n' >&2
  exit 2
fi
# Solo se necesita la ABI de cv_bridge distribuida por Humble; cargar un
# workspace local obsoleto ocultaria la frontera que este smoke debe probar.
set +u
# shellcheck disable=SC1091
source /opt/ros/humble/setup.bash
set -u
site_dir="$("$venv_dir/bin/python" - <<'PY'
import site

print(site.getsitepackages()[0])
PY
)"

PYTHONPATH="$site_dir:${PYTHONPATH:-}" /usr/bin/python3 - <<'PY'
from __future__ import annotations

import importlib.metadata

import numpy as np
from cv_bridge import CvBridge

numpy_version = importlib.metadata.version("numpy")
if numpy_version.split(".", 1)[0] != "1":
    raise SystemExit(
        f"[FAIL] cv_bridge de ROS Humble exige ABI NumPy 1.x; encontrado {numpy_version}"
    )

# Importar estas dependencias en el mismo proceso reproduce el arranque real del
# nodo Python ROS que recibe el site-packages aislado de percepcion.
import torch  # noqa: E402
import ultralytics  # noqa: E402

bridge = CvBridge()
source = np.zeros((64, 64, 3), dtype=np.uint8)
message = bridge.cv2_to_imgmsg(source, encoding="bgr8")
restored = bridge.imgmsg_to_cv2(message, desired_encoding="bgr8")
if restored.shape != source.shape or restored.dtype != source.dtype:
    raise SystemExit("[FAIL] cv_bridge altero shape o dtype en el roundtrip")

print(
    "[PASS] YOLO26/ROS ABI: "
    f"numpy={numpy_version} torch={torch.__version__} "
    f"ultralytics={ultralytics.__version__} shape={restored.shape}"
)
PY
