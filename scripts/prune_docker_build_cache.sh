#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
execute="false"
older_than="${TFG_DOCKER_PRUNE_UNTIL:-168h}"
max_cache_gib="${TFG_MAX_DOCKER_BUILD_CACHE_GIB:-30}"
all="false"
aggressive_if_needed="false"
log_dir="$repo_root/var/maintenance/docker-cache"
mkdir -p "$log_dir"

usage() {
  cat <<EOF
Uso:
  ./scripts/prune_docker_build_cache.sh [opciones]

Opciones:
  --dry-run              Solo reporta. Default.
  --execute              Ejecuta la limpieza si supera el umbral.
  --older-than DURACION  Filtro Docker until=..., default: $older_than.
  --max-cache-gib N      Umbral para limpiar, default: $max_cache_gib GiB.
  --all                  Permite borrar cache no usada aunque no este limitada por imagen padre.
  --aggressive-if-needed Si tras el prune con filtro la cache sigue por encima del umbral,
                         ejecuta una segunda pasada sin filtro until. Solo borra build cache.
  -h, --help             Muestra ayuda.

Contrato:
  - No borra imagenes versionadas ni volumenes.
  - No usa docker system prune -a.
  - Solo llama a docker builder prune con filtro until.
  - Si hay contenedores activos, falla salvo que sea dry-run.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run) execute="false"; shift ;;
    --execute) execute="true"; shift ;;
    --older-than)
      [[ $# -ge 2 ]] || { echo "Falta valor para --older-than" >&2; exit 2; }
      older_than="$2"; shift 2 ;;
    --max-cache-gib)
      [[ $# -ge 2 ]] || { echo "Falta valor para --max-cache-gib" >&2; exit 2; }
      max_cache_gib="$2"; shift 2 ;;
    --all) all="true"; shift ;;
    --aggressive-if-needed) aggressive_if_needed="true"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Opcion no soportada: $1" >&2; usage >&2; exit 2 ;;
  esac
done

command -v docker >/dev/null 2>&1 || { echo "[FAIL] docker no disponible" >&2; exit 1; }
docker info >/dev/null 2>&1 || { echo "[FAIL] docker no accesible para el usuario actual" >&2; exit 1; }

measure_cache_mib() {
  docker system df --format '{{json .}}' | python3 -c 'import json,re,sys
units={"B":1/1048576,"kB":1/1024,"KB":1/1024,"MB":1,"GB":1024,"TB":1048576}
value=0.0
for line in sys.stdin:
    try: row=json.loads(line)
    except Exception: continue
    if row.get("Type") == "Build Cache":
        m=re.match(r"([0-9.]+)\s*([A-Za-z]+)", str(row.get("Size", "0B")))
        if m: value=float(m.group(1))*units.get(m.group(2),0)
print(int(value))'
}

cache_mib="$(measure_cache_mib)"
max_cache_mib=$((max_cache_gib * 1024))
active_containers="$(docker ps -q | wc -l | tr -d ' ')"
timestamp="$(date '+%Y%m%d-%H%M%S')"
report="$log_dir/${timestamp}.txt"

{
  echo "# TFG Docker Build Cache maintenance"
  echo "timestamp=$timestamp"
  echo "execute=$execute"
  echo "older_than=$older_than"
  echo "max_cache_gib=$max_cache_gib"
  echo "all=$all"
  echo "aggressive_if_needed=$aggressive_if_needed"
  echo "active_containers=$active_containers"
  echo "cache_mib=$cache_mib"
  echo
  docker system df
} | tee "$report"

if [[ "$cache_mib" -le "$max_cache_mib" ]]; then
  echo "[PASS] Docker Build Cache dentro del umbral (${cache_mib}MiB <= ${max_cache_mib}MiB)." | tee -a "$report"
  exit 0
fi

if [[ "$execute" != "true" ]]; then
  echo "[WARN] Cache por encima del umbral. Dry-run: no se borra nada. Ejecuta con --execute para limpiar." | tee -a "$report"
  exit 2
fi

if [[ "$active_containers" != "0" ]]; then
  echo "[FAIL] Hay contenedores activos; para evitar romper ejecuciones, para runtimes antes de limpiar." | tee -a "$report" >&2
  exit 1
fi

args=(builder prune --force --filter "until=$older_than")
if [[ "$all" == "true" ]]; then
  args+=(--all)
fi

echo "[INFO] Ejecutando: docker ${args[*]}" | tee -a "$report"
docker "${args[@]}" | tee -a "$report"
echo | tee -a "$report"
docker system df | tee -a "$report"

post_cache_mib="$(measure_cache_mib)"
if [[ "$post_cache_mib" -gt "$max_cache_mib" && "$aggressive_if_needed" == "true" ]]; then
  echo "[WARN] Cache sigue por encima del umbral (${post_cache_mib}MiB > ${max_cache_mib}MiB). Segunda pasada sin filtro until." | tee -a "$report"
  aggressive_args=(builder prune --force --all)
  echo "[INFO] Ejecutando: docker ${aggressive_args[*]}" | tee -a "$report"
  docker "${aggressive_args[@]}" | tee -a "$report"
  echo | tee -a "$report"
  docker system df | tee -a "$report"
  post_cache_mib="$(measure_cache_mib)"
fi

if [[ "$post_cache_mib" -gt "$max_cache_mib" ]]; then
  echo "[WARN] Limpieza ejecutada pero la cache sigue por encima del umbral (${post_cache_mib}MiB > ${max_cache_mib}MiB)." | tee -a "$report"
  echo "[WARN] Log: $report" | tee -a "$report"
  exit 2
fi

echo "[PASS] Limpieza Docker BuildKit completada (${post_cache_mib}MiB <= ${max_cache_mib}MiB). Log: $report" | tee -a "$report"
