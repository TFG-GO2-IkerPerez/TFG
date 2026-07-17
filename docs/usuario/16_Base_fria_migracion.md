# Base fria y migracion a Ubuntu nueva

## Objetivo

Migrar el proyecto a una Ubuntu 22.04 nativa con el minimo numero de pasos manuales:

> Nota operativa 2026-06-26: el cambio a un portatil mas moderno debe hacerse
> mediante Git + base fria + validaciones, no copiando caches del host viejo.
> La guia completa de cambio de host canonico esta en
> `docs/operations/13_Migracion_portatil_ubuntu_nuevo.md` y el inventario previo
> se genera con `./scripts/export_ubuntu_migration_manifest.sh`.

1. preparar acceso LAN/VPN;
2. clonar o actualizar repositorios;
3. ejecutar un unico orquestador caliente del repo;
4. validar doctors y smokes sin abrir GUI por SSH.

La carpeta versionada es:

```text
base fria/
```

Se exporta tambien a:

```text
C:\TFG\base fria
~/TFG/base fria
```

## 1. Copiar la base fria

Desde Windows:

```powershell
cd C:\TFG\TFG
.\scripts\export_base_fria.ps1
```

Copia `C:\TFG\base fria` a USB o a la Ubuntu nueva.

## 2. Preparar acceso

En Ubuntu:

```bash
bash "base fria/00-preparar-acceso.sh"
```

Este script instala y habilita:

- `openssh-server`
- `ufw`
- Tailscale

Comportamiento de Tailscale:

- si existe `TAILSCALE_AUTHKEY`, intenta login automatico;
- si no existe, puedes pulsar Enter para saltarlo;
- si escribes `login`, abre login interactivo con timeout;
- si falla o se salta, queda como pendiente y el flujo continua.

## 3. Instalar stack

Entra por SSH:

```powershell
ssh <usuario>@<ip-lan-o-tailscale>
```

Luego ejecuta:

```bash
bash "base fria/01-instalar-stack-tfg.sh"
```

El `01` instala prerequisitos, GitHub CLI, Docker, clona o actualiza los repos y llama a:

```bash
cd ~/TFG/TFG
./scripts/tfg_ubuntu_workstation.sh all --headless
```

## 4. Orquestador caliente

Uso diario:

```bash
cd ~/TFG/TFG
./scripts/tfg_ubuntu_workstation.sh validate
./scripts/tfg_ubuntu_workstation.sh smoke --headless
```

Instalacion completa:

```bash
./scripts/tfg_ubuntu_workstation.sh all --headless
```

Solo desde escritorio Ubuntu local:

```bash
./scripts/tfg_ubuntu_workstation.sh smoke --gui-local
```

## 5. NVIDIA

El soporte NVIDIA es seguro por defecto:

- usa `ubuntu-drivers devices`;
- instala solo el driver recomendado si no hay `nomodeset`;
- no toca GRUB;
- no fuerza reinicio;
- si Secure Boot, MOK, `nomodeset` o hardware viejo bloquean la activacion, queda como `WARN/PENDING`.

Validacion:

```bash
./scripts/doctor_ubuntu_nvidia.sh
```

## 6. Evidencia

Rutas principales:

```text
~/TFG/TFG/var/host_audit/latest/
~/TFG/TFG/var/bootstrap_logs/
~/TFG/TFG/var/workstation_logs/
~/TFG/TFG/var/rosbags/
~/TFG/TFG/var/nav2_logs/
```

## 7. Reglas

- No se guardan credenciales en Git.
- No se documenta como garantizado lo que dependa de hardware no validado.
- En laboratorio o robot real, usar `source ./scripts/source_ros_lab_env.sh` y no `ROS_LOCALHOST_ONLY=1`.
