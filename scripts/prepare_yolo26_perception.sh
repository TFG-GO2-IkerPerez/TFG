#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
venv_dir="${TFG_YOLO26_VENV:-$repo_root/.deps/perception-venv}"
weights_dir="${TFG_YOLO26_WEIGHTS_DIR:-$repo_root/.deps/perception}"
model="${TFG_YOLO26_MODEL:-yolo26n}"
ultralytics_spec="${TFG_ULTRALYTICS_SPEC:-ultralytics==8.4.92}"
numpy_spec="${TFG_YOLO26_NUMPY_SPEC:-numpy==1.26.4}"
download_weights="yes"
upgrade_deps="no"
repair_dependencies="no"

usage() {
  cat <<'EOF'
Uso:
  ./scripts/prepare_yolo26_perception.sh [--no-download-weights] [--upgrade-deps]

Prepara el entorno local de percepcion real:
- crea .deps/perception-venv aislado de los paquetes Python de Ubuntu/ROS;
- instala ultralytics de forma explicita y deja lockfile reproducible;
- fija NumPy 1.x para mantener compatibilidad ABI con cv_bridge de ROS Humble;
- descarga pesos YOLO26n solo durante esta preparacion, nunca en runtime.

Variables:
  TFG_YOLO26_VENV         Ruta del venv. Default: .deps/perception-venv
  TFG_YOLO26_WEIGHTS_DIR  Ruta pesos. Default: .deps/perception
  TFG_YOLO26_MODEL        Modelo. Default: yolo26n
  TFG_ULTRALYTICS_SPEC    Spec pip explicito. Default: ultralytics==8.4.92
  TFG_YOLO26_NUMPY_SPEC   Spec NumPy compatible ROS. Default: numpy==1.26.4
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --no-download-weights)
      download_weights="no"
      shift
      ;;
    --upgrade-deps)
      upgrade_deps="yes"
      shift
      ;;
    --ultralytics-spec)
      ultralytics_spec="${2:?Falta spec pip de ultralytics}"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Argumento no reconocido: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

mkdir -p "$weights_dir" "$(dirname "$venv_dir")"

if [[ ! -x "$venv_dir/bin/python" ]]; then
  python3 -m venv "$venv_dir"
fi

venv_config="$venv_dir/pyvenv.cfg"
if [[ ! -f "$venv_config" ]]; then
  echo "Configuracion de venv no encontrada: $venv_config" >&2
  exit 5
fi

# Las primeras versiones reutilizaban paquetes apt con --system-site-packages.
# Eso mezcla extensiones compiladas para NumPy 1.x con NumPy 2.x de Ultralytics.
# La migracion conserva las ruedas ya descargadas y obliga a pip a completar las
# dependencias que antes parecian satisfechas por Ubuntu/ROS.
if grep -Eq '^include-system-site-packages[[:space:]]*=[[:space:]]*true$' "$venv_config"; then
  config_tmp="${venv_config}.tmp"
  sed 's/^include-system-site-packages[[:space:]]*=.*$/include-system-site-packages = false/' \
    "$venv_config" >"$config_tmp"
  mv "$config_tmp" "$venv_config"
  repair_dependencies="yes"
fi

if ! "$venv_dir/bin/python" -m pip --version >/dev/null 2>&1; then
  echo "pip no esta disponible en el venv de percepcion: $venv_dir" >&2
  exit 5
fi

# No instalamos "latest" implicito: una preparacion reproducible exige una
# version fijada (TFG_ULTRALYTICS_SPEC=ultralytics==X.Y.Z). El escape explicito
# TFG_ALLOW_UNPINNED_ULTRALYTICS=1 permite, a sabiendas, resolver la ultima.
spec_is_pinned="no"
case "$ultralytics_spec" in
  *"=="*|*">"*|*"<"*|*"~="*|*"@"*|*.whl|*/*) spec_is_pinned="yes" ;;
esac
if [[ "$spec_is_pinned" == "no" && "${TFG_ALLOW_UNPINNED_ULTRALYTICS:-0}" != "1" ]]; then
  echo "ultralytics sin fijar ('$ultralytics_spec'): la preparacion no instala" >&2
  echo "una version 'latest' implicita. Define una version validada con" >&2
  echo "TFG_ULTRALYTICS_SPEC=ultralytics==X.Y.Z (o, a sabiendas," >&2
  echo "TFG_ALLOW_UNPINNED_ULTRALYTICS=1 para resolver la ultima)." >&2
  exit 6
fi

# Ejecutar siempre la resolucion explicita es intencional. Comprobar solo que
# el modulo existe aceptaria silenciosamente una version distinta de la fijada.
# Pip no reinstala un requisito ya satisfecho, pero corrige un venv obsoleto.
python_isolated=(env -u PYTHONPATH PYTHONNOUSERSITE=1)
pip_install_args=(install)
if [[ "$upgrade_deps" == "yes" || "$repair_dependencies" == "yes" ]]; then
  pip_install_args+=(--upgrade --upgrade-strategy only-if-needed)
fi
"${python_isolated[@]}" "$venv_dir/bin/python" -m pip \
  "${pip_install_args[@]}" "$ultralytics_spec" "$numpy_spec"
"${python_isolated[@]}" "$venv_dir/bin/python" -m pip check
"${python_isolated[@]}" "$venv_dir/bin/python" - <<'PY'
import importlib.metadata

print("[TFG] ultralytics resuelto:", importlib.metadata.version("ultralytics"))
print("[TFG] numpy ABI resuelto:", importlib.metadata.version("numpy"))
PY

"${python_isolated[@]}" "$venv_dir/bin/python" -m pip freeze \
  >"$weights_dir/perception-python.lock.txt"
"${python_isolated[@]}" "$venv_dir/bin/python" - \
  "$weights_dir/perception-env-lock.json" "$ultralytics_spec" "$numpy_spec" <<'PY'
from __future__ import annotations

import importlib.metadata
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

path = Path(sys.argv[1])
spec = sys.argv[2]
numpy_spec = sys.argv[3]


def package_version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "not-installed"


payload = {
    "schema": "tfg.yolo26.python-env-lock.v1",
    "created_at": datetime.now(timezone.utc).isoformat(),
    "requested_ultralytics_spec": spec,
    "requested_numpy_spec": numpy_spec,
    "resolved": {
        name: package_version(name)
        for name in ("ultralytics", "torch", "opencv-python", "numpy", "matplotlib")
    },
    "venv": {"system_site_packages": False},
    "freeze": "perception-python.lock.txt",
}
path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
PY

if [[ "$download_weights" == "yes" ]]; then
  (
    cd "$weights_dir"
    "${python_isolated[@]}" "$venv_dir/bin/python" - <<PY
from pathlib import Path
from ultralytics import YOLO

model = "${model}"
target = Path(f"{model}.pt")
YOLO(str(target))
if not target.exists():
    raise SystemExit(f"No se encontro el fichero esperado: {target}")
print(target.resolve())
PY
  )
fi

cat <<EOF
[PASS] Percepcion YOLO26 preparada.
Venv:   $venv_dir
Pesos:  $weights_dir/${model}.pt
Lock:   $weights_dir/perception-env-lock.json
Runtime:
  export TFG_YOLO26_VENV="$venv_dir"
  export TFG_YOLO26_WEIGHTS="$weights_dir/${model}.pt"
EOF
