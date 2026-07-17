#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

# shellcheck disable=SC1091
source "$repo_root/scripts/lib/docker_source_fingerprint.sh"

source_repo_url="${SOURCE_REPO_URL:-https://github.com/TFG-GO2-IkerPerez/TFG}"
project_image_source_label="org.opencontainers.image.source=${source_repo_url}"
compose_project_name="${TFG_COMPOSE_PROJECT:-tfg-go2}"
vcs_ref="${VCS_REF:-$(git rev-parse --verify HEAD 2>/dev/null || echo local)}"
version_tag="${VERSION_TAG:-local}"
source_fingerprint="${TFG_SOURCE_FINGERPRINT:-$(tfg_gateway_source_fingerprint "$repo_root")}"
dependency_fingerprint="$(tfg_gateway_dependency_fingerprint "$repo_root")"
host_uid="${TFG_UID:-$(id -u 2>/dev/null || echo 1000)}"
host_gid="${TFG_GID:-$(id -g 2>/dev/null || echo 1000)}"
compose_file="${repo_root}/compose/compose.yaml"
stop_compose_project=0
release_only=0
compose_profiles=(dev voice sim hw asr-whisper asr-vosk asr-openai)

while [[ $# -gt 0 ]]; do
  case "$1" in
    --stop-compose-project)
      stop_compose_project=1
      shift
      ;;
    --release-only)
      release_only=1
      shift
      ;;
    -h|--help)
      cat <<'EOF'
Uso:
  ./scripts/build_docker_stack.sh [--release-only] [--stop-compose-project]

Sin opciones construye toda la cadena Docker. Con --release-only reutiliza
tfg/robot-app-dev:local y reconstruye solo la imagen release del gateway.
Si falta esa imagen base, vuelve automaticamente al build completo.
EOF
      exit 0
      ;;
    *)
      echo "Argumento no reconocido: $1" >&2
      exit 2
      ;;
  esac
done

if ! docker info >/dev/null 2>&1; then
  echo "Docker no tiene daemon Linux disponible. Arranca Docker Desktop o Docker Engine antes de construir imagenes." >&2
  exit 1
fi

mapfile -t tfg_containers < <(
  {
    docker ps -a --filter "label=${project_image_source_label}" --format "{{.Names}}"
    docker ps -a --filter "label=com.docker.compose.project=${compose_project_name}" --format "{{.Names}}"
  } | awk 'NF && !seen[$0]++'
)
if (( ${#tfg_containers[@]} > 0 )); then
  if (( stop_compose_project == 1 )); then
    docker compose -f "$compose_file" \
      --profile "${compose_profiles[0]}" \
      --profile "${compose_profiles[1]}" \
      --profile "${compose_profiles[2]}" \
      --profile "${compose_profiles[3]}" \
      --profile "${compose_profiles[4]}" \
      --profile "${compose_profiles[5]}" \
      --profile "${compose_profiles[6]}" \
      down --remove-orphans
  else
    printf 'Hay contenedores Docker del proyecto TFG presentes (%s). Baja el stack con "docker compose -f %s --profile dev --profile voice --profile sim --profile hw --profile asr-whisper --profile asr-vosk --profile asr-openai down --remove-orphans" o vuelve a ejecutar este script con --stop-compose-project antes de reconstruir imagenes.\n' "$(IFS=', '; echo "${tfg_containers[*]}")" "$compose_file" >&2
    exit 1
  fi
fi

if (( release_only == 1 )); then
  if ! docker image inspect tfg/robot-app-dev:local >/dev/null 2>&1; then
    echo "[WARN] Falta tfg/robot-app-dev:local; se ejecutara el build completo."
    release_only=0
  else
    installed_dependency_fingerprint="$(
      docker image inspect \
        --format '{{ index .Config.Labels "io.tfg.dependencies-fingerprint" }}' \
        tfg/robot-app-dev:local 2>/dev/null || true
    )"
    if [[ "$installed_dependency_fingerprint" != "$dependency_fingerprint" ]]; then
      echo "[WARN] Las dependencias del gateway cambiaron; se reconstruira la cadena Docker."
      release_only=0
    fi
  fi
fi

if (( release_only == 0 )); then
  docker build --file docker/base/Dockerfile --tag tfg/robot-base:local --build-arg SOURCE_REPO_URL="$source_repo_url" --build-arg VCS_REF="$vcs_ref" --build-arg VERSION_TAG="$version_tag" .
  docker build --file docker/unitree/Dockerfile --tag tfg/robot-unitree:local --build-arg BASE_IMAGE=tfg/robot-base:local --build-arg SOURCE_REPO_URL="$source_repo_url" --build-arg VCS_REF="$vcs_ref" --build-arg VERSION_TAG="$version_tag" .
  docker build --file docker/dev/Dockerfile --tag tfg/robot-app-dev:local --build-arg BASE_IMAGE=tfg/robot-unitree:local --build-arg HOST_UID="$host_uid" --build-arg HOST_GID="$host_gid" --build-arg SOURCE_REPO_URL="$source_repo_url" --build-arg VCS_REF="$vcs_ref" --build-arg VERSION_TAG="$version_tag" --build-arg TFG_DEPENDENCY_FINGERPRINT="$dependency_fingerprint" .
fi

docker build --file docker/release/Dockerfile --tag tfg/robot-release:local --build-arg BASE_IMAGE=tfg/robot-app-dev:local --build-arg SOURCE_REPO_URL="$source_repo_url" --build-arg VCS_REF="$vcs_ref" --build-arg VERSION_TAG="$version_tag" --build-arg TFG_SOURCE_FINGERPRINT="$source_fingerprint" .
docker image prune -f --filter "label=${project_image_source_label}"

if (( release_only == 1 )); then
  echo "Imagen Docker release del gateway actualizada sobre robot-app-dev existente."
else
  echo "Cadena Docker local lista: robot-base, robot-unitree, robot-app-dev y robot-release."
fi
echo "Huella gateway release: $source_fingerprint"
echo "Huella dependencias gateway: $dependency_fingerprint"
