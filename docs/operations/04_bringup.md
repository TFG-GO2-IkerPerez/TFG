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

## Parada

```bash
docker compose -f compose/compose.yaml down --remove-orphans
```
