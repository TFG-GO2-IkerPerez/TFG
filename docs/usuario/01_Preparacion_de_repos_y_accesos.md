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
