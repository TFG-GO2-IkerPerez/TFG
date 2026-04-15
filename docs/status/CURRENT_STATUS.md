# Current Status

El bootstrap oficial ya esta cerrado de extremo a extremo. El repositorio publico tiene CI, Docker, Compose, proteccion de ramas y publicacion automatica en GHCR validadas.

Validado en esta fase:

- `python -m pytest -q`: correcto en host
- `docker compose -f compose/compose.yaml config`: correcto
- `python tools/pre_push_check.py`: correcto en Windows con Docker Desktop activo
- `scripts/cold_reset_tfg_docker.ps1`: correcto, bajando el stack y eliminando `tfg-go2_ros2_build`, `tfg-go2_ros2_install`, `tfg-go2_ros2_log` y `tfg-go2_pip_cache`
- `scripts/docker_image_inventory.ps1`: ahora inventaria imagenes, contenedores y volumenes TFG
- `scripts/validate_repo.ps1`: correcto desde estado frio, con build de la cadena local, smoke del gateway y recreacion controlada de los 4 volumenes TFG
- `scripts/validate_ghcr_release.ps1`: confirmado como bloqueo limpio de GHCR, fallando al primer `docker pull` con mensaje explicito de `unauthorized` y referencia a `read:packages`
- GitHub Actions ya esta en ramas compatibles con Node 24 (`actions/checkout@v6`, `actions/setup-python@v6`)
- `C:\TFG\LOCAL\LOCALTFG`: poblado, validado y pusheado a `https://github.com/ikerperez12/LOCALTFG.git`
- PR `#1`: mergeada por `squash` hacia `integration`
- workflow `integration`: correcto y con publicacion completada
- PR `#2`: mergeada por `squash` hacia `main`
- workflow `main`: correcto y con publicacion completada
- PR `#4`: mergeada por `squash` hacia `main` con la ruta GHCR/release
- PR `#5`: mergeada por `squash` hacia `main` con el hardening de Actions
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

- Docker Windows ya responde en `desktop-linux`
- `validate_ghcr_release.ps1` falla por `unauthorized` al hacer `docker pull` de `ghcr.io/tfg-go2-ikerperez/*:stable`
- el token actual de `gh` solo tiene `gist`, `read:org`, `repo` y `workflow`; si se quiere inspeccionar GHCR o autenticar `docker login ghcr.io` desde `gh`, hace falta `read:packages`
- el perfil `hw-release` sigue pendiente de homologacion en Ubuntu 22.04 nativo

Hardening pendiente cuando haya mas revisores humanos:

- subir `main` a 1 aprobacion obligatoria sin endurecer antes de tiempo el flujo diario

Observaciones tecnicas abiertas:

- `robot-release` sigue teniendo un peso cercano a `robot-app-dev`; el bootstrap es correcto, pero la optimizacion de tamano queda como mejora posterior no bloqueante
