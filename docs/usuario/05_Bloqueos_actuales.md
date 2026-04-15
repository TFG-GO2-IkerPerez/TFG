# Bloqueos actuales

## GitHub

- `gh` ya esta instalado y autenticado en esta maquina, pero los scripts deben autodetectarlo aunque no este en PATH
- si quieres listar paquetes o versiones GHCR desde `gh`, o autenticar `docker login ghcr.io` desde `gh auth token`, el token actual necesita `read:packages`
- cuando exista al menos un segundo revisor humano estable, conviene subir `main` a 1 aprobacion obligatoria

## Operativa

- Docker Windows ya esta operativo en `desktop-linux`; para una validacion reproducible usar `cold_reset_tfg_docker` antes de `validate_repo` o `validate_ghcr_release`
- la validacion fria TFG elimina solo `tfg-go2_ros2_build`, `tfg-go2_ros2_install`, `tfg-go2_ros2_log` y `tfg-go2_pip_cache`; no hacer podas globales fuera de ese flujo
- `validate_ghcr_release` falla ahora por `unauthorized` al hacer pull de `ghcr.io/tfg-go2-ikerperez/*:stable`; hay que hacer publicos los paquetes GHCR o autenticarse con `read:packages` antes de repetir
- revisar `_legacy_parent_content_20260414` antes de borrarlo definitivamente
- revisar `_git_metadata_quarantine_20260414` antes de borrarlo definitivamente
- no usar `C:\TFG\LOCAL` padre como repo; el unico repo privado operativo es `C:\TFG\LOCAL\LOCALTFG`
- mantener `LOCALTFG` como laboratorio privado ya versionado, no como carpeta de copia manual
- mantener fuera del repo oficial material legacy, PDFs, pruebas no homologadas y scripts WSL/Jazzy
- si reaparecen imagenes Docker `<none>` del proyecto, usar `scripts\docker_image_inventory.ps1` y `scripts\prune_tfg_docker_artifacts.ps1`; no ejecutar podas globales sin revisar el inventario
- la cadena Docker ya esta saneada, pero sigue pendiente una futura optimizacion de tamano para separar mejor `robot-release` de `robot-app-dev`

## Hardware

- falta homologar Ubuntu 22.04 nativo para `hw-release`
- falta validar `Go2W + D1` reales
- faltan contratos finales con vision, brazo y orquestacion externa
