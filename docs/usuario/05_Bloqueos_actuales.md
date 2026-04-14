# Bloqueos actuales

## GitHub

- la PR oficial `#1` ya existe como `draft` desde `promote/bootstrap-docker-migration` hacia `integration`
- falta revisar el resultado del workflow `validate` de la PR `#1`
- falta probar GHCR con push real desde Actions
- `gh` ya esta instalado y autenticado en esta maquina, pero los scripts deben autodetectarlo aunque no este en PATH

## Operativa

- en esta sesion `docker info` falla contra `//./pipe/dockerDesktopLinuxEngine`; mientras no vuelva el daemon, no se pueden repetir validaciones Docker locales
- revisar `_legacy_parent_content_20260414` antes de borrarlo definitivamente
- revisar `_git_metadata_quarantine_20260414` antes de borrarlo definitivamente
- no usar `C:\TFG\LOCAL` padre como repo; el unico repo privado operativo es `C:\TFG\LOCAL\LOCALTFG`
- mantener `LOCALTFG` como laboratorio privado ya versionado, no como carpeta de copia manual
- mantener fuera del repo oficial material legacy, PDFs, pruebas no homologadas y scripts WSL/Jazzy
- si reaparecen imagenes Docker `<none>` del proyecto, usar `scripts\docker_image_inventory.ps1` y `scripts\prune_tfg_docker_artifacts.ps1`; no ejecutar podas globales sin revisar el inventario
- la cadena Docker ya esta saneada, pero sigue pendiente una futura optimizacion de tamano para separar mejor `robot-release` de `robot-app-dev`

## Hardware

- falta validar `Go2W + D1` reales
- falta cerrar configuracion real de red/DDS
- faltan contratos finales con vision, brazo y orquestacion externa
