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
- rama oficial `promote/bootstrap-docker-migration`: preparada para PR hacia `integration`
- rama oficial `integration`: creada en GitHub desde `main`
- remoto local `lab` configurado en `C:\TFG\TFG` hacia `https://github.com/ikerperez12/LOCALTFG.git`
- `C:\TFG\LOCAL` padre ya no es un repo Git operativo; su metadata Git antigua quedo en cuarentena local y el unico repo privado operativo es `C:\TFG\LOCAL\LOCALTFG`
- las copias accidentales del padre `C:\TFG\LOCAL` se movieron a `_legacy_parent_content_20260414` para limpieza reversible

Bloqueo actual de infraestructura:

- falta abrir PR hacia `integration`, ejecutar Actions y validar GHCR
- la org esta en plan `free` y el repo oficial sigue `PRIVATE`; para aplicar branch protection real hay que hacerlo publico o subir de plan

Observacion tecnica abierta:

- `robot-release` sigue teniendo un peso cercano a `robot-app-dev`; el bootstrap es correcto, pero la optimizacion de tamano queda como mejora posterior no bloqueante
