# TFG Robot Go2W + D1

Repositorio oficial del TFG para control por voz, orquestacion ROS 2 y futura integracion con `Go2W + D1`.

La rama oficial deja de tomar `WSL2 + Jazzy` como estrategia canonica. A partir de este bootstrap, el modelo soportado es:

- `Windows + Docker Desktop + backend Linux interno` para `dev`, `voice` y `sim`
- `Ubuntu 22.04 nativo + Docker Engine` para `hw`
- `ROS 2 Humble + rmw_cyclonedds_cpp` como base ROS oficial

## Modelo de trabajo

- `repo privado`: laboratorio, spikes y limpieza antes de compartir
- `repo oficial`: integracion compartida, CI, GHCR, contratos y estados estables
- promocion curada: lo estable entra por `promote/* -> integration -> main`

La documentacion de gobierno y flujo Git vive en [docs/governance/README.md](docs/governance/README.md).

## Layout oficial

```text
.github/              workflows, CODEOWNERS y PR template
compose/              docker compose con perfiles
deps/                 manifiestos reproducibles de dependencias externas
docker/               imagenes base, unitree, dev y release
docs/                 arquitectura, operaciones, estado, usuario y gobierno
ros2_ws/src/          paquetes ROS 2 del proyecto
scripts/              bootstrap, build, run y validacion
tests/                pruebas Python del flujo mock
tools/                utilidades internas y legado archivado
var/                  runtime local no critico
```

## Arranque rapido

### Windows

```powershell
.\scripts\bootstrap_dev.ps1
.\scripts\run_mock_stack.ps1
.\scripts\validate_repo.ps1
```

### Ubuntu

```bash
./scripts/bootstrap_dev.sh
./scripts/run_mock_stack.sh
./scripts/validate_repo.sh
```

### Validacion desde GHCR

```bash
./scripts/validate_ghcr_release.sh
```

### Hardware nativo desde GHCR

```bash
./scripts/run_hw_release.sh
```

### Makefile opcional

```bash
make bootstrap
make sim-up
make test
```

## Mantenimiento Docker

Inventario rapido:

```powershell
.\scripts\docker_image_inventory.ps1
```

Limpieza segura de residuos del proyecto:

```powershell
.\scripts\prune_tfg_docker_artifacts.ps1
```

Si necesitas reconstruir con el stack TFG levantado, baja primero Compose o usa:

```powershell
.\scripts\build_docker_stack.ps1 -StopComposeProject
```

## Imagenes y perfiles

Imagenes locales:

- `tfg/robot-base:local`
- `tfg/robot-unitree:local`
- `tfg/robot-app-dev:local`
- `tfg/robot-release:local`

Perfiles de Compose:

- `dev`
- `voice`
- `sim`
- `hw`
- `release`
- `hw-release`
- `asr-whisper`
- `asr-vosk`

## Documentacion

- indice general: [docs/README.md](docs/README.md)
- arquitectura: [docs/architecture/01_system_architecture.md](docs/architecture/01_system_architecture.md)
- operaciones: [docs/operations/01_installation.md](docs/operations/01_installation.md)
- estado actual: [docs/status/README.md](docs/status/README.md)
- tareas manuales del usuario: [docs/usuario/README.md](docs/usuario/README.md)
- gobierno del repo: [docs/governance/README.md](docs/governance/README.md)
- politica de material legacy: [docs/legacy/README.md](docs/legacy/README.md)

## Estado actual

Ya esta dentro del repo oficial:

- nuevo layout `ros2_ws`
- paquetes ROS 2 migrados desde `LOCAL`
- manifiesto `deps/robot.repos`
- cadena Docker reproducible
- inventario y poda selectiva de artefactos Docker TFG
- Compose con perfiles
- hooks `pre-commit` y `pre-push`
- workflows base para PR, `integration`, `main` y `release`
- pruebas Python y smoke mock
- validacion local completa con `scripts/validate_repo.ps1`

Ya validado en GitHub:

- promociones `integration` y `main`
- publicacion automatica de imagenes en GHCR

Pendiente por cerrar manualmente:

- validar consumo desde GHCR en un host local con Docker activo
- validar `hw` con `Go2W + D1` reales sobre Ubuntu 22.04 nativo
