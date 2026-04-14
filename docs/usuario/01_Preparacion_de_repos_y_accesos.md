# Preparacion de repos y accesos

## Estado actual

- repo oficial local: `C:\TFG\TFG`
- repo oficial remoto: `https://github.com/TFG-GO2-IkerPerez/TFG.git`
- rama de bootstrap oficial: `promote/bootstrap-docker-migration`
- repo privado/laboratorio local: `C:\TFG\LOCAL\LOCALTFG`
- repo privado/laboratorio remoto: `https://github.com/ikerperez12/LOCALTFG.git`

El repo `LOCALTFG` ya existe y esta limpio, pero al detectarlo solo contenia `.git` y `.gitattributes`. Se usara como laboratorio privado ordenado, no como carpeta de copia manual.

`C:\TFG\LOCAL` padre no debe usarse como repo. Su metadata Git antigua se movio a cuarentena local para evitar que VS Code/Git detecten dos repos privados activos. Las copias accidentales del padre se movieron a `_legacy_parent_content_20260414`.

## Reglas

- no subir `.venv`, `.skills`, `.playwright-mcp`, capturas `ui-mobile-*.png`, caches, modelos grandes ni carpetas `- copia`
- no guardar tokens en `.env`, `.env.example`, documentacion, issues ni commits
- usar commits pequenos y con Conventional Commits
- trabajar en privado primero y promover al oficial solo snapshots limpios

## Remotos recomendados

En el repo oficial se mantiene:

```powershell
git -C C:\TFG\TFG remote -v
```

El laboratorio privado queda configurado como remoto secundario local:

```powershell
git -C C:\TFG\TFG remote add lab https://github.com/ikerperez12/LOCALTFG.git
```

En el laboratorio privado:

```powershell
git -C C:\TFG\LOCAL\LOCALTFG remote -v
```

Debe apuntar a:

```text
origin  https://github.com/ikerperez12/LOCALTFG.git
```
