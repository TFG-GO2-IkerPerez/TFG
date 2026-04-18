# Modelo de repositorio

## Arbol comun

El proyecto mantiene un arbol comun promocionable que debe ser identico en:

- `LOCALTFG`
- `TFG`

Ese arbol comun contiene:

- codigo del producto
- bootstrap y validacion comunes
- documentacion publica
- gobierno y operaciones compartidas

## Carpeta `PRIVADO/`

Solo `LOCALTFG` contiene `PRIVADO/`.

Ahi se agrupa lo no promocionable:

- tooling de desarrollo remoto privado
- memoria operativa local
- instrucciones locales y ayudas no promocionables
- documentacion privada
- utilidades de promocion hacia `TFG`

## Regla

La frontera oficial es:

`TFG == LOCALTFG - PRIVADO - artefactos locales`
