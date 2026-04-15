# Bloqueos actuales

## GitHub y GHCR

- `gh` sirve para repos, ramas, PRs, issues y workflows con permisos normales de repositorio
- para inspeccionar paquetes GHCR privados o autenticar `docker login ghcr.io` desde `gh auth token`, la sesion necesita `read:packages`
- `validate_ghcr_release` usa `stable` por defecto para validar siempre el canal estable oficial
- si GHCR responde `unauthorized` o `denied`, el bloqueo real es visibilidad privada del paquete o falta de autenticacion con `read:packages`
- la politica vigente de ramas es `PR + validate + 0 approvals`; no hay aprobacion obligatoria mientras no exista un segundo revisor humano real

## Operativa

- Docker Windows ya esta operativo en `desktop-linux`; para una validacion reproducible usar `cold_reset_tfg_docker` antes de `validate_repo` o `validate_ghcr_release`
- la validacion fria TFG elimina solo `tfg-go2_ros2_build`, `tfg-go2_ros2_install`, `tfg-go2_ros2_log` y `tfg-go2_pip_cache`
- no hacer podas globales de Docker fuera de ese flujo
- si reaparecen imagenes Docker `<none>` del proyecto, usar `scripts\docker_image_inventory.ps1` y `scripts\prune_tfg_docker_artifacts.ps1`

## Hardware

- falta homologar Ubuntu 22.04 nativo para `hw-release`
- falta validar `Go2W + D1` reales
- faltan contratos finales con vision, brazo y orquestacion externa
