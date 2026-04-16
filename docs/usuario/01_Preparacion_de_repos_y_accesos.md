# Preparacion de repos y accesos

## Ruta recomendada

- clon local oficial: `C:\TFG\TFG` en Windows o `~/TFG/TFG` en Linux
- remoto oficial: `https://github.com/TFG-GO2-IkerPerez/TFG.git`

## Reglas basicas

- no subir `.venv`, `.skills`, caches, capturas, modelos grandes ni material temporal
- no guardar tokens en `.env`, `.env.example`, documentacion, issues ni commits
- usar commits pequeños y con mensajes claros
- promover al repo oficial solo snapshots limpios y revisables

## Politica actual de ramas

- `main` e `integration` exigen PR y `validate`
- `required_approving_review_count = 0`
- no hay push directo, force-push ni borrado de rama

## Comprobaciones minimas

```powershell
git -C C:\TFG\TFG remote -v
git -C C:\TFG\TFG branch --show-current
git -C C:\TFG\TFG status --short --branch
```

Si trabajas con un espejo adicional o un remoto auxiliar, tratalo como opcional y no lo documentes como requisito para instalar o validar el proyecto.

## Acceso remoto basico al host Ubuntu

Si el host Ubuntu 22.04 va a administrarse desde otro PC:

1. en el primer arranque habilita SSH minimo manual antes de clonar el repo;
2. clona `TFG` en `~/TFG/TFG`;
3. ejecuta `./scripts/bootstrap_ubuntu_ssh.sh` en el host Ubuntu;
4. desde Windows ejecuta `.\scripts\bootstrap_windows_ssh_client.ps1`;
5. valida el host con `./scripts/doctor_ssh_access.sh`.

La ruta documentada completa queda en:

- [10 Ubuntu 22.04 Desktop nativo](10_Ubuntu_22_04_Desktop_nativo.md)
- [12 Acceso remoto SSH](12_Acceso_remoto_SSH.md)
