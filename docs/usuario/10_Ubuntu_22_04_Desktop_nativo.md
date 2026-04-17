# Ubuntu 22.04 Desktop nativo

## Objetivo

Dejar un host Ubuntu 22.04 nativo listo para:

- bootstrap completo del repo oficial;
- validacion mock y de release;
- diagnostico y bundle auditable;
- futura ejecucion de `hw-release`.

## Flujo recomendado

1. instalar Ubuntu 22.04.5 Desktop;
2. clonar `TFG`;
3. ejecutar `./scripts/bootstrap_native_tfg.sh`;
4. completar `gh auth login` cuando el bootstrap lo pida;
5. validar doctores y bundle.

## Base minima previa

Si la maquina es totalmente nueva:

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl git python3 python3-pip python3-venv openssh-server
sudo systemctl enable --now ssh
sudo ufw allow OpenSSH
```

## Clonado del repo oficial

```bash
mkdir -p ~/TFG
cd ~/TFG
git clone https://github.com/TFG-GO2-IkerPerez/TFG.git
cd ~/TFG/TFG
git fetch origin
git checkout -B promote/dual-host-readiness origin/promote/dual-host-readiness
chmod +x ./scripts/*.sh
```

## Bootstrap nativo

```bash
cd ~/TFG/TFG
./scripts/bootstrap_native_tfg.sh
```

Ese bootstrap:

- valida prerequisitos del host;
- instala Docker, `gh` y base Python;
- instala ROS y utilidades graficas del host;
- abre `gh auth login` si hace falta;
- autentica GHCR con `gh auth token`;
- prepara `.venv`, dependencias y hooks;
- construye imagenes si Docker ya es usable en la sesion actual;
- ejecuta validacion mock cuando procede;
- genera evidencia y bundle.

Importante: si Docker ya esta instalado pero la sesion actual aun no heredo el grupo `docker`, el bootstrap lo marca como pendiente y no lo trata como fallo fatal.

## Si el host va a operarse desde otro PC

Ejecuta tambien:

```bash
cd ~/TFG/TFG
./scripts/bootstrap_ubuntu_ssh.sh
./scripts/doctor_ssh_access.sh
```

Cuando ya hayas probado el acceso por clave desde el otro PC:

```bash
cd ~/TFG/TFG
./scripts/bootstrap_ubuntu_ssh.sh --disable-password
./scripts/doctor_ssh_access.sh
```

## Validacion base

```bash
cd ~/TFG/TFG
./scripts/validate_repo.sh
./scripts/validate_ghcr_release.sh
./scripts/inventory_tfg_stack.sh
./scripts/doctor_ubuntu_host.sh
./scripts/doctor_ros_graphics.sh
./scripts/collect_ubuntu_audit_bundle.sh
```

## Resultado esperado

Se considera cerrada esta fase cuando existan:

- Ubuntu 22.04 nativo instalado y usable;
- Docker y `gh` operativos;
- repo clonado y bootstrap completado;
- stack mock validable;
- bundle de auditoria generado;
- SSH listo si el host va a operarse desde otro PC.
