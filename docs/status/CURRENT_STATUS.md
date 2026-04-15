# Current Status

El repositorio oficial ya dispone de una base estable para desarrollo, validacion y demostracion.

## Validado

- `python -m pytest -q`
- `docker compose -f compose/compose.yaml config`
- `python tools/pre_push_check.py`
- `scripts/cold_reset_tfg_docker.ps1`
- `scripts/docker_image_inventory.ps1`
- `scripts/validate_repo.ps1`
- workflows de PR y `main` en GitHub Actions
- publicacion automatica de imagenes en GHCR

## Estado operativo

- Windows usa Docker Desktop con backend Linux para `dev`, `voice`, `sim` y validacion de release
- Ubuntu 22.04 nativo comparte el mismo flujo y añade `hw` y `hw-release`
- `main` e `integration` exigen PR y `validate`, con `0` aprobaciones requeridas
- el canal estable de consumo publicado es `stable`

## Bloqueos actuales

- `validate_ghcr_release` sigue bloqueado mientras `stable` no quede accesible desde el host de consumo
- el perfil `hw-release` sigue pendiente de homologacion en Ubuntu 22.04 nativo
- falta la validacion con `Go2W + D1` reales
- faltan contratos finales con vision, brazo y orquestacion externa

## Observaciones tecnicas

- `robot-release` sigue cerca de `robot-app-dev` en tamano y puede optimizarse en una fase posterior
