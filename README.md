# TFG Robot Go2W + D1

Proyecto de TFG orientado a control por voz, orquestacion ROS 2 e integracion progresiva con `Go2W + D1`.

## Entornos soportados

- `Windows + Docker Desktop + backend Linux` para `dev`, `voice`, `sim` y validacion de release
- `Ubuntu 22.04 nativo + Docker Engine/Compose` para el mismo flujo y, ademas, `hw` y `hw-release`
- `ROS 2 Humble + rmw_cyclonedds_cpp` como base ROS soportada

## Inicio rapido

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

### Validacion de la release publicada

Windows:

```powershell
.\scripts\cold_reset_tfg_docker.ps1
.\scripts\validate_ghcr_release.ps1
```

Ubuntu:

```bash
./scripts/cold_reset_tfg_docker.sh
./scripts/validate_ghcr_release.sh
```

### Hardware en Ubuntu nativo

```bash
./scripts/run_hw_release.sh
```

## Flujo operativo

- `validate_repo` valida el stack local del repositorio
- `validate_ghcr_release` valida la imagen publicada en GHCR
- `run_hw_release` queda reservado a Ubuntu 22.04 nativo con acceso al hardware real

## Estructura principal

```text
.github/              workflows, CODEOWNERS y plantillas
compose/              perfiles Compose del proyecto
deps/                 manifiestos versionados de dependencias externas
docker/               imagenes base, unitree, dev y release
docs/                 arquitectura, operaciones, estado, gobierno y guias de usuario
ros2_ws/src/          paquetes ROS 2 del proyecto
scripts/              bootstrap, build, ejecucion y validacion
tests/                pruebas Python y smoke tests
tools/                utilidades internas
```

## Documentacion

- indice general: [docs/README.md](docs/README.md)
- arquitectura: [docs/architecture/01_system_architecture.md](docs/architecture/01_system_architecture.md)
- operaciones: [docs/operations/01_installation.md](docs/operations/01_installation.md)
- gobierno del repositorio: [docs/governance/README.md](docs/governance/README.md)
- guias manuales de uso: [docs/usuario/README.md](docs/usuario/README.md)
- estado actual y bloqueos tecnicos: [docs/status/README.md](docs/status/README.md)
