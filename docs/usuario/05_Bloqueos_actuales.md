# Bloqueos actuales

## GitHub

- falta abrir PR oficial desde `promote/bootstrap-docker-migration` hacia `integration`
- falta configurar branch protection en `main` e `integration`
- falta probar GHCR con push real desde Actions
- `gh` no esta instalado en esta maquina; si se necesita automatizar repos/protecciones, instalar `gh` o exponer token local temporal fuera del repo

## Operativa

- revisar `_legacy_parent_content_20260414` antes de borrarlo definitivamente
- revisar `_git_metadata_quarantine_20260414` antes de borrarlo definitivamente
- no usar `C:\TFG\LOCAL` padre como repo; el unico repo privado operativo es `C:\TFG\LOCAL\LOCALTFG`
- mantener `LOCALTFG` como laboratorio privado ya versionado, no como carpeta de copia manual
- mantener fuera del repo oficial material legacy, PDFs, pruebas no homologadas y scripts WSL/Jazzy

## Hardware

- falta validar `Go2W + D1` reales
- falta cerrar configuracion real de red/DDS
- faltan contratos finales con vision, brazo y orquestacion externa
