# Siguientes pasos y tutoriales

## Ahora

1. poblar `C:\TFG\LOCAL\LOCALTFG` desde el snapshot validado
2. crear commits logicos en `LOCALTFG`
3. pushear `LOCALTFG` a `https://github.com/ikerperez12/LOCALTFG.git`
4. pushear la rama oficial `codex/bootstrap-docker-migration`
5. abrir PR oficial hacia `integration`

## Despues

1. aplicar branch protection
2. validar GHCR con Actions
3. invitar profesores solo cuando `integration` sea estable
4. preparar Ubuntu 22.04 nativo para `hw`

## Si hace falta automatizar GitHub

Ruta recomendada:

```powershell
winget install --id GitHub.cli
gh auth login
```

No guardar tokens en el repositorio.
