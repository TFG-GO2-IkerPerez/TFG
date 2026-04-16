# Preparacion de hosts y Docker

## Estrategia real del proyecto

El proyecto comparte un mismo contrato operativo en dos hosts:

- `Windows + Docker Desktop + WSL2` para desarrollo, mock, release y auditoria
- `Ubuntu 22.04 nativo + Docker Engine` para el mismo flujo y, ademas, hardware real

La diferencia esta en el host, no en el producto:

- en Windows, Docker Desktop pone el backend de contenedores;
- en Ubuntu nativo, el backend es Docker Engine local.

## Que se acepta hoy en Windows

- Docker Desktop con integracion WSL
- Ubuntu 22.04 en WSL2 como shell principal
- validacion contractual mock
- consumo y validacion de release
- ROS visual con `rviz2`
- Gazebo si el host WSL tiene el paquete disponible
- bundles de diagnostico e inventario

## Que sigue reservado a Ubuntu nativo

- DDS real de laboratorio
- Wi-Fi y multicast del robot real
- `hw-release`
- cierre fisico con `Go2W + D1`

## Comando recomendado en Windows + WSL2

```powershell
$env:GH_TOKEN = "<tu_token>"
cd C:\TFG\TFG
.\scripts\bootstrap_wsl_tfg.ps1 -Distro Ubuntu-22.04
```

Ese wrapper:

- valida Docker Desktop y WSL2,
- entra en `Ubuntu-22.04`,
- ejecuta el bootstrap unificado,
- detecta la GPU NVIDIA si esta disponible y la deja fijada en `~/.config/tfg/wsl.graphics.env`,
- deja logs por fase en `var/bootstrap_logs`,
- genera bundle y evidencia operativa.

## Comando recomendado en Ubuntu 22.04 nativo

```bash
cd ~/TFG/TFG
chmod +x ./scripts/*.sh
export GH_TOKEN="<tu_token>"
./scripts/bootstrap_native_tfg.sh
```

Ese wrapper:

- valida prerequisitos del host,
- instala ROS Humble desktop y herramientas graficas del host nativo,
- autentica `gh` y GHCR si hace falta,
- prepara `.venv` y dependencias,
- construye imagenes,
- levanta el stack mock,
- ejecuta campañas mock,
- corre doctores y genera bundle.

## Validacion base por host

### Windows

```powershell
cd C:\TFG\TFG
.\scripts\validate_repo.ps1
.\scripts\validate_mock_campaigns.ps1
.\scripts\collect_diagnostics.ps1
```

### Ubuntu

```bash
cd ~/TFG/TFG
./scripts/validate_repo.sh
./scripts/validate_mock_campaigns.sh
./scripts/collect_diagnostics.sh
```

## Regla operativa

- Windows es ruta valida para mock, voz, GUI y release.
- Ubuntu 22.04 nativo es la referencia para DDS, robot real y `hw-release`.
- La VM completa no es la estrategia principal mientras WSLg funcione bien.
- Los bundles de diagnostico deben bastar para auditar otra maquina sin depender de memoria o capturas.
