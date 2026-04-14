#!/usr/bin/env bash
set -euo pipefail

namespace="${TFG_GHCR_NAMESPACE:-ghcr.io/tfg-go2-ikerperez}"
tag="${1:-${TFG_RELEASE_TAG:-stable}}"

images=(
  "robot-base"
  "robot-unitree"
  "robot-app-dev"
  "robot-release"
)

for image in "${images[@]}"; do
  ref="${namespace}/${image}:${tag}"
  echo "Pulling ${ref}"
  docker pull "${ref}"
done

echo "GHCR images pulled for tag ${tag}"
