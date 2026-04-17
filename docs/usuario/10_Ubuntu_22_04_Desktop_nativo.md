# Ubuntu 22.04 Desktop nativo

## Fecha de corte

Guia revisada el **2026-04-16**.

## Objetivo

Dejar un host Ubuntu 22.04 nativo listo para:

- bootstrap completo del proyecto,
- validacion mock y de release,
- diagnostico y bundle auditable,
- preflight DDS,
- futura ejecucion de `hw-release`.

## 1. Descargar la ISO oficial

Fuentes oficiales:

- ISO: [releases.ubuntu.com/jammy](https://releases.ubuntu.com/jammy/)
- Docker Engine: [docs.docker.com/engine/install/ubuntu](https://docs.docker.com/engine/install/ubuntu/)
- GitHub CLI: [cli.github.com](https://cli.github.com/)

ISO recomendada:

- `ubuntu-22.04.5-desktop-amd64.iso`

## 2. Verificar checksum

En Windows:

```powershell
cd C:\ISO\ubuntu
Get-FileHash .\ubuntu-22.04.5-desktop-amd64.iso -Algorithm SHA256
```

En Linux:

```bash
grep ubuntu-22.04.5-desktop-amd64.iso SHA256SUMS | sha256sum -c -
```

## 3. Crear USB y preparar dual boot

- usa Rufus o herramienta equivalente;
- crea un USB de al menos 8 GB;
- usa GPT + UEFI salvo que tu equipo requiera otra cosa;
- reserva `80-120 GB` para Ubuntu si vas a trabajar con ROS, Docker e imagenes.

## 4. Primer arranque en Ubuntu

Si vas a manejar esta maquina desde otro PC, habilita SSH minimo antes de clonar el repo:

```bash
sudo apt-get update
sudo apt-get install -y openssh-server
sudo systemctl enable --now ssh
sudo ufw allow OpenSSH
hostname
hostname -I
```

Luego instala tambien la base minima general:

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl git python3 python3-pip python3-venv
```

## 5. Clonar el repo oficial

```bash
mkdir -p ~/TFG
cd ~/TFG
git clone https://github.com/TFG-GO2-IkerPerez/TFG.git
cd ~/TFG/TFG
git fetch origin
git checkout -B promote/dual-host-readiness origin/promote/dual-host-readiness
```

## 6. Bootstrap recomendado

```bash
cd ~/TFG/TFG
chmod +x ./scripts/*.sh
export GH_TOKEN="<tu_token>"
./scripts/bootstrap_native_tfg.sh
```

Si el host va a operarse desde otro PC, ejecuta tambien:

```bash
cd ~/TFG/TFG
./scripts/bootstrap_ubuntu_ssh.sh
./scripts/doctor_ssh_access.sh
```

Ese script:

- valida prerequisitos del host,
- instala ROS Humble desktop y herramientas graficas del host,
- autentica `gh` y GHCR,
- prepara `.venv` y dependencias,
- construye imagenes,
- levanta el stack mock,
- ejecuta campañas mock,
- corre doctores,
- genera `var/diagnostics/bundles/latest.zip`,
- deja logs por fase en `var/bootstrap_logs`.

## 7. Validacion base y GHCR

```bash
cd ~/TFG/TFG
./scripts/validate_repo.sh
./scripts/validate_ghcr_release.sh
```

## 8. Doctor, inventario y bundle

```bash
cd ~/TFG/TFG
./scripts/inventory_tfg_stack.sh
./scripts/doctor_ubuntu_host.sh
./scripts/doctor_ros_graphics.sh
./scripts/collect_ubuntu_audit_bundle.sh
```

Artefactos esperados:

- `var/host_audit/latest/summary.json`
- `var/diagnostics/bundles/latest.zip`
- `var/mock_reports/latest.json`

## 9. Preflight DDS

Antes de hardware real:

```bash
echo "$ROS_DOMAIN_ID"
echo "$RMW_IMPLEMENTATION"
echo "$CYCLONEDDS_URI"
ip -brief addr
ip route
ros2 multicast receive
ros2 multicast send
sudo ufw status
```

Si hace falta fijar interfaz:

```bash
python3 tools/network/render_cyclonedds_config.py --interface <tu-interfaz-real> --output ~/cyclonedds.xml --overwrite
export CYCLONEDDS_URI="file://$HOME/cyclonedds.xml"
```

## 10. Plantilla de variables del host

```bash
mkdir -p ~/.config/tfg
cp env/ubuntu.desktop.env.example ~/.config/tfg/ubuntu.desktop.env
set -a
source ~/.config/tfg/ubuntu.desktop.env
set +a
```

## 11. Cierre de esta fase

Se considera cerrada cuando existan:

- Ubuntu 22.04 nativo instalado y usable
- Docker y `gh` operativos
- repo clonado y bootstrap completado
- campañas mock en verde
- bundle de auditoria generado
- preflight DDS preparado

## 12. Sigue fuera de cierre

- `run_hw_release.sh` con robot real
- validacion real de `Go2W + D1`
- cierre de contratos externos finales
