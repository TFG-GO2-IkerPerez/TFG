# Bring-up

## Mock

### Windows

```powershell
.\scripts\run_mock_stack.ps1
```

### Ubuntu

```bash
./scripts/run_mock_stack.sh
```

## Hardware

Solo en Ubuntu 22.04 nativo:

```bash
./scripts/run_hw_stack.sh
```

## Release desde GHCR

Validacion de la imagen publicada sin build local:

```powershell
.\scripts\cold_reset_tfg_docker.ps1
.\scripts\validate_ghcr_release.ps1
```

o en Unix:

```bash
./scripts/cold_reset_tfg_docker.sh
./scripts/validate_ghcr_release.sh
```

## Hardware desde GHCR

Solo en Ubuntu 22.04 nativo:

```bash
./scripts/run_hw_release.sh
```

## Parada

```bash
./scripts/down_tfg_stack.sh
```
