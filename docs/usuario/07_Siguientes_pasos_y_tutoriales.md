# Siguientes pasos manuales

## Que hacer ahora mismo en Windows

Ruta corta y canonica:

```powershell
cd C:\TFG\LOCAL\LOCALTFG
.\scripts\bootstrap_wsl_tfg.ps1 -Distro Ubuntu-22.04
```

Con esto dejas en una sola pasada:

- Docker Desktop integrado con `Ubuntu-22.04`,
- host WSL preparado,
- ROS visual y Gazebo instalados,
- `gh` y GHCR listos,
- stack mock validado,
- validacion Linux resumida con `doctor_bootstrap_ready.sh`.

## Que hacer en una Ubuntu 22.04 nueva

Ruta corta y canonica:

```bash
bash /media/$USER/<nombre-del-pendrive>/tfg_cold_ssh.sh
# despues, ya por SSH:
bash ~/tfg_cold_start_v2.sh
```

Ese tutorial completo esta en:

- `10_Ubuntu_22_04_Desktop_nativo.md`

## Que hacer si solo quieres validar sin reinstalar nada

### Windows

```powershell
cd C:\TFG\LOCAL\LOCALTFG
.\scripts\validate_repo.ps1
.\scripts\validate_mock_campaigns.ps1
.\scripts\doctor_tfg_host.ps1
.\scripts\collect_diagnostics.ps1
```

### WSL o Ubuntu

```bash
cd /mnt/c/TFG/LOCAL/LOCALTFG
./scripts/doctor_bootstrap_ready.sh
./scripts/doctor_bootstrap_ready.sh --with-mock
```

## Que tutorial usar segun el caso

- host y estrategia general: `02_Preparacion_de_hosts_y_Docker.md`
- DDS y robot real: `03_Red_y_robot_real.md`
- pruebas y aceptacion: `04_Pruebas_de_laboratorio.md`
- Ubuntu nativo 22.04: `10_Ubuntu_22_04_Desktop_nativo.md`
- Windows + WSL2 + Docker Desktop: `11_Windows_WSL2_ROS_GUI.md`
- recordatorios recurrentes: `09_Tutoriales_de_referencia.md`

## Orden recomendado

1. dejar hoy Windows + WSL en verde con el bootstrap unificado;
2. trabajar hoy con mocks, voz, `rviz2` y Gazebo desde esa base;
3. ejecutar `tfg_cold_ssh.sh` desde el pendrive y despues `tfg_cold_start_v2.sh` por SSH en la Ubuntu nueva;
4. cerrar la parte Linux con `./scripts/doctor_bootstrap_ready.sh`;
5. reservar el robot real y DDS final para la siguiente validacion de laboratorio.
