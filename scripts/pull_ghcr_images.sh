#!/usr/bin/env bash
set -euo pipefail

namespace="${TFG_GHCR_NAMESPACE:-ghcr.io/tfg-go2-ikerperez}"
tag="${1:-${TFG_RELEASE_TAG:-stable}}"
package_suffix="-internal"

if [[ "${tag}" == "stable" || "${tag}" =~ ^v ]]; then
  package_suffix=""
fi

images=(
  "robot-base${package_suffix}"
  "robot-unitree${package_suffix}"
  "robot-app-dev${package_suffix}"
  "robot-release${package_suffix}"
)
default_release_image="${namespace}/robot-release${package_suffix}:${tag}"
export TFG_RELEASE_IMAGE="${TFG_RELEASE_IMAGE:-${default_release_image}}"

for image in "${images[@]}"; do
  ref="${namespace}/${image}:${tag}"
  echo "Pulling ${ref}"
  if ! output="$(docker pull "${ref}" 2>&1)"; then
    if grep -Eqi "unauthorized|denied" <<<"${output}"; then
      echo "No se pudo descargar ${ref}. GHCR devolvio unauthorized: la imagen sigue privada o este cliente no esta autenticado con read:packages." >&2
    else
      echo "No se pudo descargar ${ref}." >&2
      echo "${output}" >&2
    fi
    exit 1
  fi
done

echo "GHCR images pulled for tag ${tag}"
