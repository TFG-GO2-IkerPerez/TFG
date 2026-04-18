# Bloqueos actuales

## Fecha de corte

Estado revisado el **2026-04-15**.

## Uso de esta página

Aquí solo deben aparecer bloqueos vivos, verificables y derivados del roadmap maestro. Si un punto ya tiene evidencia de cierre, sale de esta página.

## Bloqueos vivos

Nota operativa:

- El bloqueo Git del repo oficial quedó resuelto el **2026-04-15** con la PR `#13` mergeada y la PR `#14` de sincronización también mergeada.
- El contador `origin/main...origin/integration` puede seguir mostrando historia distinta por squash, pero el diff material entre ramas quedó limpio.

### Ubuntu nativo y `hw-release`

- `hw-release` sigue sin homologación real en Ubuntu 22.04 nativo.
- Todavía no existe evidencia real de DDS funcional en host Ubuntu nativo.
- Sigue pendiente ejecutar `run_hw_release.sh` en el host nativo con evidencia documentada.

### Integración real con robot y brazo

- No existen todavía adaptadores reales cerrados para `Go2W` y `D1`.
- No hay validación real completa de `Go2W + D1`.
- Los contratos finales con visión, brazo y orquestación externa siguen abiertos.

### Validación nativa del camino auditable

- La observabilidad mínima útil ya existe en Windows y en el stack contractual, pero falta su validación real en un host Ubuntu 22.04 nativo.
- Falta ejecutar en la máquina objetivo el circuito completo `bootstrap -> doctor -> bundle -> DDS preflight`.
- Hasta que ese circuito exista con evidencia real, el camino nativo sigue siendo un bloqueo vivo.

## Criterio para sacar un bloqueo de esta página

- El bloqueo `hw` sale cuando exista evidencia real en Ubuntu 22.04 nativo.
- El bloqueo de integración real sale cuando `Go2W` y `D1` funcionen bajo el contrato HRI fijado.
- El bloqueo del camino nativo sale cuando exista una pasada real documentada de `bootstrap`, `doctor`, `bundle` y DDS en Ubuntu 22.04.
