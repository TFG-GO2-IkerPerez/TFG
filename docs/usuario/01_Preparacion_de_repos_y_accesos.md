# Preparacion de repos y accesos

## Rutas de referencia

- repo oficial local: `C:\TFG\TFG`
- repo oficial remoto: `https://github.com/TFG-GO2-IkerPerez/TFG.git`
- repo privado local: `C:\TFG\LOCAL\LOCALTFG`
- repo privado remoto: `https://github.com/ikerperez12/LOCALTFG.git`

## Reglas

- no subir `.venv`, `.skills`, `.playwright-mcp`, capturas, caches, modelos grandes ni material temporal
- no guardar tokens en `.env`, `.env.example`, documentacion, issues ni commits
- usar commits pequenos y con mensajes claros
- trabajar en privado primero y promover al oficial solo snapshots limpios

## Politica actual de ramas

- `main` e `integration` exigen PR y `validate`
- `required_approving_review_count = 0`
- no hay push directo, force-push ni borrado de rama

## Remotos recomendados

En el repo oficial:

```powershell
git -C C:\TFG\TFG remote -v
```

Si se quiere trabajar con ambos remotos en una sola carpeta local:

```powershell
git -C C:\TFG\TFG remote add lab https://github.com/ikerperez12/LOCALTFG.git
```

En el repo privado:

```powershell
git -C C:\TFG\LOCAL\LOCALTFG remote -v
```
