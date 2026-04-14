#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

source_repo_url="${SOURCE_REPO_URL:-https://github.com/TFG-GO2-IkerPerez/TFG}"
vcs_ref="${VCS_REF:-local}"
version_tag="${VERSION_TAG:-local}"
host_uid="${TFG_UID:-$(id -u 2>/dev/null || echo 1000)}"
host_gid="${TFG_GID:-$(id -g 2>/dev/null || echo 1000)}"

if ! docker info >/dev/null 2>&1; then
  echo "Docker no tiene daemon Linux disponible. Arranca Docker Desktop o Docker Engine antes de construir imagenes." >&2
  exit 1
fi

docker image rm -f tfg/robot-release:local >/dev/null 2>&1 || true
docker image rm -f tfg/robot-app-dev:local >/dev/null 2>&1 || true
docker image rm -f tfg/robot-unitree:local >/dev/null 2>&1 || true
docker image rm -f tfg/robot-base:local >/dev/null 2>&1 || true

docker build --file docker/base/Dockerfile --tag tfg/robot-base:local --build-arg SOURCE_REPO_URL="$source_repo_url" --build-arg VCS_REF="$vcs_ref" --build-arg VERSION_TAG="$version_tag" .
docker build --file docker/unitree/Dockerfile --tag tfg/robot-unitree:local --build-arg BASE_IMAGE=tfg/robot-base:local --build-arg SOURCE_REPO_URL="$source_repo_url" --build-arg VCS_REF="$vcs_ref" --build-arg VERSION_TAG="$version_tag" .
docker build --file docker/dev/Dockerfile --tag tfg/robot-app-dev:local --build-arg BASE_IMAGE=tfg/robot-unitree:local --build-arg HOST_UID="$host_uid" --build-arg HOST_GID="$host_gid" --build-arg SOURCE_REPO_URL="$source_repo_url" --build-arg VCS_REF="$vcs_ref" --build-arg VERSION_TAG="$version_tag" .
docker build --file docker/release/Dockerfile --tag tfg/robot-release:local --build-arg BASE_IMAGE=tfg/robot-app-dev:local --build-arg SOURCE_REPO_URL="$source_repo_url" --build-arg VCS_REF="$vcs_ref" --build-arg VERSION_TAG="$version_tag" .

echo "Cadena Docker local lista: robot-base, robot-unitree, robot-app-dev y robot-release."
