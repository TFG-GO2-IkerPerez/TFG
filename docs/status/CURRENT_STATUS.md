# Current Status

El repositorio oficial ya no es un placeholder. Tiene estructura, CI configurada, Docker, contratos base y documentacion viva.

Validado en esta fase:

- `python -m pytest -q`: correcto en host
- `docker compose -f compose/compose.yaml config`: correcto
- `python tools/pre_push_check.py`: correcto en Windows con Docker Desktop activo
- `scripts/validate_repo.ps1`: correcto con Docker, smoke del gateway y build de la cadena local
- scripts de higiene Docker preparados para inventario y poda selectiva de residuos TFG
- cadena local auditada: 4 imagenes `tfg/*` etiquetadas y sin residuos `<none>` tras el saneamiento
- `C:\TFG\LOCAL\LOCALTFG`: poblado, validado y pusheado a `https://github.com/ikerperez12/LOCALTFG.git`
- rama oficial `promote/bootstrap-docker-migration`: publicada y conectada a la PR `#1` hacia `integration`
- rama oficial `integration`: creada en GitHub desde `main`
- repo oficial `TFG-GO2-IkerPerez/TFG`: publicado en GitHub como `PUBLIC`
- branch protection aplicada en modo bootstrap:
  - `integration`: PR obligatoria y check `validate`
  - `main`: PR obligatoria y check `validate`
- remoto local `lab` configurado en `C:\TFG\TFG` hacia `https://github.com/ikerperez12/LOCALTFG.git`
- `C:\TFG\LOCAL` padre ya no es un repo Git operativo; su metadata Git antigua quedo en cuarentena local y el unico repo privado operativo es `C:\TFG\LOCAL\LOCALTFG`
- las copias accidentales del padre `C:\TFG\LOCAL` se movieron a `_legacy_parent_content_20260414` para limpieza reversible

Bloqueo actual de infraestructura:

- revisar el resultado del workflow `pr` de la PR `#1` y corregir cualquier fallo antes del merge
- falta validar GHCR en merges reales hacia `integration` y `main`
- el daemon Docker local no responde en esta sesion de Windows; `docker info` falla contra `dockerDesktopLinuxEngine`

Hardening pendiente cuando haya mas revisores humanos:

- subir `main` a 1 aprobacion obligatoria sin endurecer antes de tiempo el flujo diario

Observacion tecnica abierta:

- `robot-release` sigue teniendo un peso cercano a `robot-app-dev`; el bootstrap es correcto, pero la optimizacion de tamano queda como mejora posterior no bloqueante
