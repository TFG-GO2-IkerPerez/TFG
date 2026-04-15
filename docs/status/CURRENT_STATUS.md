# Current Status

El repositorio oficial ya dispone de una base estable para desarrollo, validación y demostración.

## Validado

- `python -m pytest -q`
- `docker compose -f compose/compose.yaml config`
- `python tools/pre_push_check.py`
- `scripts/cold_reset_tfg_docker.ps1`
- `scripts/docker_image_inventory.ps1`
- `scripts/validate_repo.ps1`
- workflows de PR y `main` en GitHub Actions
- publicación automática de imágenes en GHCR
- hardening del parser y del `voice_gateway` frente a falsos positivos y path traversal

## Estado operativo

- Windows usa Docker Desktop con backend Linux para `dev`, `voice`, `sim` y validación de release
- Ubuntu 22.04 nativo comparte el mismo flujo y añade `hw` y `hw-release`
- `main` e `integration` exigen PR y `validate`, con `0` aprobaciones requeridas
- el canal estable de consumo publicado es `stable`
- el stack mock expone roles explícitos de bridge, estado y feedback dentro de `mock_hw`
- la política GHCR ya separa paquetes públicos e internos

## Bloqueos actuales

- `validate_ghcr_release` sigue bloqueado mientras el cliente local no tenga `read:packages` o `stable` no quede pública
- el perfil `hw-release` sigue pendiente de homologación en Ubuntu 22.04 nativo
- falta la validación con `Go2W + D1` reales
- faltan contratos finales con visión, brazo y orquestación externa

## Observaciones técnicas

- `robot-release` sigue cerca de `robot-app-dev` en tamaño y puede optimizarse en una fase posterior
