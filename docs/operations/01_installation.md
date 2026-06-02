# Instalacion

## Punto de entrada

Hay dos caminos soportados y deben leerse por separado:

- **Ubuntu 22.04 nativo, maquina nueva**: [docs/usuario/10_Ubuntu_22_04_Desktop_nativo.md](../usuario/10_Ubuntu_22_04_Desktop_nativo.md)
- **Windows + WSL2 + Docker Desktop**: [docs/usuario/11_Windows_WSL2_ROS_GUI.md](../usuario/11_Windows_WSL2_ROS_GUI.md)

## Regla simple

- si la maquina aun no tiene repo ni tooling base, usa la guia de **Ubuntu 22.04 nativo**;
- si vas a trabajar desde **Windows con Docker Desktop y WSL2**, usa la guia de **Windows + WSL2**;
- no mezcles ambos recorridos en la misma pasada.

## Flujo soportado en Ubuntu nueva

La secuencia publica queda reducida a cinco pasos:

1. ejecutar `tfg-cold-ssh.sh` en la Ubuntu nueva;
2. entrar por SSH desde el PC controlador;
3. subir y lanzar `tfg-cold-start-v2.sh`;
4. completar `gh auth login` cuando lo pida;
5. validar con `./scripts/doctor_bootstrap_ready.sh`.

Despues, la rutina diaria del host queda en:

```bash
./scripts/update_host_repos.sh
./scripts/doctor_bootstrap_ready.sh
source ./scripts/source_ros_env.sh
```

Y el uso local de ROS, Gazebo y `rosbag2` queda documentado en:

- [docs/usuario/13_ROS2_Gazebo_rosbag.md](../usuario/13_ROS2_Gazebo_rosbag.md)

## Flujo soportado en Windows + WSL2

La secuencia publica queda en:

1. abrir PowerShell en `C:\TFG\LOCAL\LOCALTFG`;
2. ejecutar `.\scripts\bootstrap_wsl_tfg.ps1 -Distro Ubuntu-22.04`;
3. abrir la distro WSL;
4. validar dentro de WSL con `./scripts/doctor_bootstrap_ready.sh`;
5. usar `validate_repo.ps1` y `validate_mock_campaigns.ps1` desde Windows solo cuando quieras la pasada contractual completa.

## Script de validacion unificada

Para Linux host o WSL, el comando corto es:

```bash
./scripts/doctor_bootstrap_ready.sh
```

Si quieres anadir tambien la pasada mock:

```bash
./scripts/doctor_bootstrap_ready.sh --with-mock
```

Ese wrapper agrupa:

- `doctor_ssh_access.sh` cuando aplica;
- `doctor_ubuntu_host.sh`;
- `doctor_wsl_graphics.sh` cuando aplica;
- `doctor_ros_graphics.sh`;
- `collect_ubuntu_audit_bundle.sh`;
- `validate_mock_campaigns.sh` solo si pasas `--with-mock`.

Los resumenes quedan en:

- `var/host_audit/latest/doctor_bootstrap_ready_summary.txt`
- `var/host_audit/latest/doctor_bootstrap_ready_summary.json`
- `var/diagnostics/bundles/latest.zip`
