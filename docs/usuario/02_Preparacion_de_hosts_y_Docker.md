# Preparacion de hosts y Docker

## Que guia usar primero

No uses esta pagina como tutorial de arranque inicial.

- maquina Ubuntu nueva: [10_Ubuntu_22_04_Desktop_nativo.md](10_Ubuntu_22_04_Desktop_nativo.md)
- Windows + Docker Desktop + WSL2: [11_Windows_WSL2_ROS_GUI.md](11_Windows_WSL2_ROS_GUI.md)

Esta pagina queda como referencia de estrategia y de reparto entre hosts.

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
cd C:\TFG\LOCAL\LOCALTFG
.\scripts\bootstrap_wsl_tfg.ps1 -Distro Ubuntu-22.04
```

## Comando recomendado en Ubuntu 22.04 nativo

En maquina nueva, usa el lanzador frio desde pendrive:

```bash
bash ~/tfg-cold-start-v2.sh
```

Si el repo ya esta clonado, puedes relanzar solo el wrapper interno:

```bash
cd ~/TFG/LOCAL/LOCALTFG
./scripts/bootstrap_native_tfg.sh
```

## Validacion base por host

### Windows

```powershell
cd C:\TFG\LOCAL\LOCALTFG
.\scripts\validate_repo.ps1
.\scripts\validate_mock_campaigns.ps1
.\scripts\doctor_tfg_host.ps1
.\scripts\collect_diagnostics.ps1
```

### Ubuntu o WSL

```bash
cd ~/TFG/TFG
./scripts/doctor_bootstrap_ready.sh
./scripts/doctor_bootstrap_ready.sh --with-mock
```

## Regla operativa

- Windows es ruta valida para mock, voz, GUI y release.
- Ubuntu 22.04 nativo es la referencia para DDS, robot real y `hw-release`.
- La VM completa no es la estrategia principal mientras WSLg funcione bien.
- Los bundles de diagnostico deben bastar para auditar otra maquina sin depender de memoria o capturas.
