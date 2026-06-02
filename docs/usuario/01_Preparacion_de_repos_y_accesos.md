# Preparacion de repos y accesos

## Rutas de referencia

- repo oficial local: `C:\TFG\TFG`
- repo oficial remoto: `https://github.com/TFG-GO2-IkerPerez/TFG.git`
- repo canonico local: `C:\TFG\LOCAL\LOCALTFG`
- repo canonico remoto: `https://github.com/ikerperez12/LOCALTFG.git`

## Reglas

- trabajar en `LOCALTFG` y promover a `TFG` solo el arbol comun
- no subir tokens, caches, capturas, modelos grandes ni material temporal
- no sacar contenido privado fuera de `PRIVADO/`
- usar commits pequenos y con mensajes claros

## Regla de frontera

- `LOCALTFG` contiene arbol comun + `PRIVADO/`
- `TFG` contiene solo el arbol comun
- la promocion correcta es `LOCALTFG - PRIVADO -> TFG`

## Acceso remoto comun

Para una Ubuntu nativa nueva, la secuencia soportada es:

1. `tfg-cold-ssh.sh` localmente en la Ubuntu;
2. conexion SSH desde el PC controlador;
3. `tfg-cold-start-v2.sh` por SSH;
4. `gh auth login` cuando se pida;
5. validacion de doctors comunes.

Si existe `LOCALTFG/PRIVADO/`, el cold-start comun lanzara despues la extension privada.
