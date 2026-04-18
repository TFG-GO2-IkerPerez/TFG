# Acceso remoto SSH

## Objetivo

Dejar el host Ubuntu 22.04 accesible por SSH desde otro PC sin depender de capas privadas.

## Camino recomendado

1. habilitar SSH minimo en la Ubuntu nueva;
2. ejecutar `tfg_cold_ssh.sh`;
3. probar el acceso desde el otro PC;
4. ejecutar `tfg_cold_start_v2.sh`;
5. cuando ya haya clave probada, desactivar password con `./scripts/bootstrap_ubuntu_ssh.sh --disable-password`.

## Pre-clone minimo

Nada mas arrancar la maquina nueva:

```bash
sudo apt-get update
sudo apt-get install -y openssh-server
sudo systemctl enable --now ssh
sudo ufw allow OpenSSH
hostname
hostname -I
```

## Cliente Windows

Desde el PC Windows:

```powershell
cd C:\TFG\LOCAL\LOCALTFG
.\scripts\bootstrap_windows_ssh_client.ps1 -UserName <usuario_ubuntu> -PrimaryHost <hostname_o_ip_principal> -LanHost <ip_lan>
```

Aliases minimos:

- `tfg-ubuntu`
- `tfg-ubuntu-lan`

Prueba basica:

```powershell
ssh tfg-ubuntu
```
