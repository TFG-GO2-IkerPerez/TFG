# Checklist de cierre

## Antes de promover a `TFG`

- `validate_repo` en verde
- `validate_ghcr_release` en verde o bloqueo manual documentado con exactitud
- `PRIVADO/` ordenado y sin fugas al arbol comun
- diff limpio de material privado fuera de `PRIVADO/`
- politica GHCR reflejada correctamente
- `integration` alineada con `main` o PR de sincronizacion ya preparada

## Antes de considerar el stack listo

- Windows validado para `dev`, `voice`, `sim` y `release`
- Ubuntu preparado para el mismo flujo base y pendiente de validacion nativa
- `run_hw_release` reservado a Ubuntu nativo
- mocks explicitos disponibles para base, brazo, estado y feedback
- runner de escenarios mock disponible y ejecutado al menos una vez

## Antes de hardware real

- Ubuntu 22.04 nativo preparado
- Docker Engine y Compose instalados
- red del robot comprobada
- `ROS_DOMAIN_ID` definido
- `validate_ghcr_release.sh` ejecutado antes de `run_hw_release.sh`
- resultado de `ros2 multicast receive/send` registrado
- estado de UFW revisado y documentado
- interfaz efectiva de CycloneDDS identificada
- si hizo falta fijar interfaz, `cyclonedds.xml` preparado y guardado en el host

## Antes de cerrar una promocion funcional

- la PR funcional ya no esta en `CONFLICTING`
- checks de GitHub revisados despues de la sincronizacion de ramas
- el estado real del repo oficial coincide con el arbol comun de `LOCALTFG`
- si `validate` fallo, el log fallido ya fue leido con `gh run view --log-failed`
