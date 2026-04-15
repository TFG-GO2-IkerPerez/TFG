# Instalacion

## Entornos soportados

### Windows

- Docker Desktop
- backend Linux interno de Docker Desktop
- valido para `dev`, `voice`, `sim` y validacion de release

### Ubuntu 22.04 nativo

- Docker Engine
- Docker Compose v2
- valido para `dev`, `voice`, `sim`, validacion de release, `hw` y `hw-release`

## Preparacion inicial

### PowerShell

```powershell
.\scripts\bootstrap_dev.ps1
.\scripts\docker_image_inventory.ps1
```

### Bash

```bash
./scripts/bootstrap_dev.sh
./scripts/docker_image_inventory.sh
```

## Que deja preparado

- `.venv`
- `pre-commit`
- `pre-push`
- imagenes Docker locales

## Dependencias externas

El manifiesto [deps/robot.repos](C:\TFG\TFG\deps\robot.repos) fija las fuentes externas. Si necesitas un checkout local adicional:

```bash
./scripts/bootstrap_deps.sh
```

## Higiene Docker

Si aparecen imagenes `<none>` del proyecto TFG, primero revisa el inventario y despues limpia solo los residuos del proyecto:

```powershell
.\scripts\docker_image_inventory.ps1
.\scripts\prune_tfg_docker_artifacts.ps1
```

Si necesitas una validacion desde estado limpio:

```powershell
.\scripts\cold_reset_tfg_docker.ps1
.\scripts\validate_repo.ps1
```

Si necesitas reconstruir mientras hay contenedores TFG presentes:

```powershell
.\scripts\build_docker_stack.ps1 -StopComposeProject
```
