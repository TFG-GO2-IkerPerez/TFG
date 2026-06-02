# Base fria portable

Esta carpeta es la unica pieza que necesitas copiar a una Ubuntu 22.04 nueva antes de tener los repos.

## Flujo minimo

1. En la Ubuntu nueva, ejecuta:

   ```bash
   bash "base fria/00-preparar-acceso.sh"
   ```

   Esto prepara SSH, firewall y Tailscale. Si existe `TAILSCALE_AUTHKEY`, autentica la VPN; si no existe, imprime login interactivo o deja Tailscale pendiente.

2. Entra por SSH desde Windows o desde otro equipo:

   ```powershell
   ssh <usuario>@<ip-lan-o-tailscale>
   ```

3. En la Ubuntu nueva, ejecuta:

   ```bash
   bash "$HOME/TFG/base fria/01-instalar-stack-tfg.sh"
   ```

   Si todavia no has copiado la carpeta a `~/TFG/base fria`, ejecuta el `01` desde donde tengas esta carpeta.

## Variables utiles

- `TFG_SUDO_PASSWORD`: password sudo si quieres automatizar sin prompt.
- `TFG_SSH_PUBLIC_KEY`: clave publica SSH a instalar.
- `TAILSCALE_AUTHKEY`: auth key efimera de Tailscale.
- `TFG_TAILSCALE_ACCEPT_DNS`: `true` o `false`; por defecto `false`.
- `TFG_TAILSCALE_LOGIN_TIMEOUT`: segundos para login interactivo.
- `TFG_BRANCH`: rama publica, por defecto `promote/dual-host-readiness`.
- `LOCALTFG_BRANCH`: rama privada, por defecto `cx/remote-dev-stack`.

## Que queda fuera

- No se edita GRUB.
- No se fuerza `nomodeset`.
- No se reinicia la maquina.
- No se guardan credenciales en Git.

Despues de clonar el repo, el mando pasa a:

```bash
cd ~/TFG/TFG
./scripts/tfg_ubuntu_workstation.sh all --headless
```
