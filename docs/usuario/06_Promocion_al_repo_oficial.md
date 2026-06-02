# Promocion al repo oficial

## Objetivo

Promover desde `LOCALTFG` a `TFG` solo el arbol comun, sin arrastrar contenido de `PRIVADO/`.

## Regla

La promocion correcta es:

`LOCALTFG - PRIVADO - artefactos locales -> TFG`

## Flujo recomendado

1. validar el cambio en `LOCALTFG`;
2. comprobar que lo privado esta realmente dentro de `PRIVADO/`;
3. ejecutar el helper privado de promocion;
4. revisar el diff final en `TFG`;
5. abrir la PR o preparar el snapshot oficial.

## Helper de promocion

Windows:

```powershell
cd C:\TFG\LOCAL\LOCALTFG
.\PRIVADO\scripts\promote_common_tree.ps1
```

Linux:

```bash
cd ~/TFG/LOCAL/LOCALTFG
./PRIVADO/scripts/promote_common_tree.sh
```

Los helpers:

- copian solo los ficheros rastreados fuera de `PRIVADO/`;
- eliminan del destino los rastreados que ya no existan en el arbol comun;
- abortan si el origen o el destino tienen cambios locales sin confirmar.
