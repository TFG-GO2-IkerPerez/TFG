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
$env:GH_TOKEN = "<tu_token>"
cd C:\TFG\TFG
.\scripts\bootstrap_wsl_tfg.ps1 -Distro Ubuntu-22.04
```

### Bash

```bash
export GH_TOKEN="<tu_token>"
cd ~/TFG/TFG
./scripts/bootstrap_native_tfg.sh
```

## Que deja preparado

- `.venv`
- `pre-commit`
- `pre-push`
- imagenes Docker locales
- WSL2 listo para ROS visual y Docker Desktop en Windows
- host Ubuntu 22.04 nativo con ROS Humble desktop y herramientas graficas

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
