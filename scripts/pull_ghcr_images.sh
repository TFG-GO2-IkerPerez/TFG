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
  if ! output="$(docker pull "${ref}" 2>&1)"; then
    if printf '%s' "${output}" | grep -Eqi 'unauthorized|denied'; then
      echo "No se pudo descargar ${ref}. GHCR responde unauthorized/denied: revisa la visibilidad del paquete o autentica gh/docker con scope read:packages." >&2
    else
      printf '%s\n' "${output}" >&2
    fi
    exit 1
  fi
done

echo "GHCR images pulled for tag ${tag}"
