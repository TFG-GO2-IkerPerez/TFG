# Current Status

El bootstrap oficial ya esta cerrado de extremo a extremo. El repositorio publico tiene CI, Docker, Compose, proteccion de ramas y publicacion automatica en GHCR validadas.

Validado en esta fase:

- `python -m pytest -q`: correcto en host
- `docker compose -f compose/compose.yaml config`: correcto
- `python tools/pre_push_check.py`: correcto en Windows con Docker Desktop activo
- `scripts/validate_repo.ps1`: correcto con Docker, smoke del gateway y build de la cadena local
- scripts de higiene Docker preparados para inventario y poda selectiva de residuos TFG
- cadena local auditada: 4 imagenes `tfg/*` etiquetadas y sin residuos `<none>` tras el saneamiento
- `C:\TFG\LOCAL\LOCALTFG`: poblado, validado y pusheado a `https://github.com/ikerperez12/LOCALTFG.git`
- PR `#1`: mergeada por `squash` hacia `integration`
- workflow `integration`: correcto y con publicacion completada
- PR `#2`: mergeada por `squash` hacia `main`
- workflow `main`: correcto y con publicacion completada
- ruta preparada para validar consumo desde GHCR con `validate_ghcr_release`
- ruta preparada para `hw` desde imagen publicada con `run_hw_release`
- repo oficial `TFG-GO2-IkerPerez/TFG`: publicado en GitHub como `PUBLIC`
- branch protection aplicada en modo bootstrap:
  - `integration`: PR obligatoria y check `validate`
  - `main`: PR obligatoria y check `validate`
- remoto local `lab` configurado en `C:\TFG\TFG` hacia `https://github.com/ikerperez12/LOCALTFG.git`
- `C:\TFG\LOCAL` padre ya no es un repo Git operativo; su metadata Git antigua quedo en cuarentena local y el unico repo privado operativo es `C:\TFG\LOCAL\LOCALTFG`
- las copias accidentales del padre `C:\TFG\LOCAL` se movieron a `_legacy_parent_content_20260414` para limpieza reversible

Bloqueos actuales:

- el daemon Docker local no responde en esta sesion de Windows; `docker info` falla contra `dockerDesktopLinuxEngine`
- si se quiere inspeccionar GHCR desde `gh`, la autenticacion actual necesita `read:packages`

Hardening pendiente cuando haya mas revisores humanos:

- subir `main` a 1 aprobacion obligatoria sin endurecer antes de tiempo el flujo diario

Observaciones tecnicas abiertas:

- `robot-release` sigue teniendo un peso cercano a `robot-app-dev`; el bootstrap es correcto, pero la optimizacion de tamano queda como mejora posterior no bloqueante
- GitHub Actions avisa de deprecacion futura de Node 20 en `actions/checkout@v4` y `actions/setup-python@v5`; no bloquea ahora, pero conviene revisarlo mas adelante
