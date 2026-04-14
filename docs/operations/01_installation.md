# Instalacion

## Entornos soportados

### Windows

- Docker Desktop
- backend Linux interno de Docker Desktop
- valido para `dev`, `voice`, `sim`

### Ubuntu 22.04 nativo

- Docker Engine
- Docker Compose v2
- entorno oficial para `hw`

## Bootstrap

### PowerShell

```powershell
.\scripts\bootstrap_dev.ps1
```

### Bash

```bash
./scripts/bootstrap_dev.sh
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
