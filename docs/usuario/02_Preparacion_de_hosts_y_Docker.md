# Preparacion de hosts y Docker

## Windows

Uso permitido:

- desarrollo
- pruebas con mocks
- gateway de voz
- build de imagenes genericas

Ruta:

```powershell
.\scripts\bootstrap_dev.ps1
.\scripts\run_mock_stack.ps1
.\scripts\validate_repo.ps1
```

Windows usa Docker Desktop con backend Linux interno. No es la ruta oficial para el robot real.

## Ubuntu 22.04 nativo

Uso obligatorio:

- pruebas `hw`
- robot real `Go2W + D1`
- validacion de red DDS con `network_mode: host`

Ruta:

```bash
./scripts/bootstrap_dev.sh
./scripts/run_hw_stack.sh
```

## Variables base

Copiar `.env.example` a `.env` solo si se necesitan valores locales. No versionar `.env`.
