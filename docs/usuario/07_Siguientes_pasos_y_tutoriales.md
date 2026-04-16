# Siguientes pasos manuales

## Qué hacer ahora mismo en Windows

Ruta corta y canónica:

```powershell
$env:GH_TOKEN='<tu_token>'
cd C:\TFG\TFG
.\scripts\bootstrap_wsl_tfg.ps1 -Distro Ubuntu-22.04
```

Con esto dejas en una sola pasada:

- Docker Desktop integrado con `Ubuntu-22.04`,
- host WSL preparado,
- ROS visual y Gazebo instalados,
- `gh` y GHCR listos,
- stack mock validado,
- doctores y artefactos generados.

## Qué hacer mañana en Ubuntu 22.04 nativo

Ruta corta y canónica:

```bash
cd ~/TFG/TFG
chmod +x ./scripts/*.sh
export GH_TOKEN='<tu_token>'
./scripts/bootstrap_native_tfg.sh
```

Ese tutorial completo está en:

- `10_Ubuntu_22_04_Desktop_nativo.md`

## Qué hacer si solo quieres validar sin reinstalar nada

### Windows

```powershell
cd C:\TFG\TFG
.\scripts\validate_repo.ps1
.\scripts\validate_mock_campaigns.ps1
.\scripts\doctor_tfg_host.ps1
.\scripts\collect_diagnostics.ps1
```

### WSL o Ubuntu

```bash
cd /mnt/c/TFG/TFG
./scripts/doctor_ubuntu_host.sh
./scripts/doctor_wsl_graphics.sh
./scripts/doctor_ros_graphics.sh
```

## Qué tutorial usar según el caso

- host y estrategia general: `02_Preparacion_de_hosts_y_Docker.md`
- DDS y robot real: `03_Red_y_robot_real.md`
- pruebas y aceptación: `04_Pruebas_de_laboratorio.md`
- Ubuntu nativo 22.04: `10_Ubuntu_22_04_Desktop_nativo.md`
- Windows + WSL2 + GUI: `11_Windows_WSL2_ROS_GUI.md`
- recordatorios recurrentes: `09_Tutoriales_de_referencia.md`

## Orden recomendado

1. dejar hoy Windows + WSL en verde con el bootstrap unificado;
2. trabajar hoy con mocks, voz, `rviz2` y Gazebo desde esa base;
3. mañana clonar en Ubuntu 22.04 nativo y ejecutar el bootstrap unificado nativo;
4. reservar el robot real y DDS final para la siguiente validación de laboratorio.
