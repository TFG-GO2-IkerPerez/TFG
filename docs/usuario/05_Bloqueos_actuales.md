# Bloqueos actuales

## Fecha de corte

Estado revisado el **2026-04-16**.

## Uso de esta pagina

Aqui solo deben quedar bloqueos vivos y verificables. Los requisitos de token o de autenticacion no se consideran bloqueo si el flujo ya esta documentado y funciona con `gh auth login`.

## Bloqueos vivos

### Ubuntu nativo y `hw-release`

- `hw-release` sigue sin homologacion real en Ubuntu 22.04 nativo.
- Sigue pendiente una pasada completa `bootstrap -> doctor -> bundle -> preflight DDS` en la maquina objetivo.
- No existe todavia evidencia real de descubrimiento DDS funcional en el host nativo final.

### Integracion real con robot y brazo

- No existen todavia adaptadores reales cerrados para `Go2W` y `D1`.
- No hay validacion fisica completa de `Go2W + D1`.
- Los contratos finales con vision, brazo y orquestacion externa siguen abiertos.

## Criterio de salida

- El bloqueo nativo sale cuando exista una pasada real documentada en Ubuntu 22.04 nativo.
- El bloqueo `hw-release` sale cuando el perfil hardware arranque y quede trazado con evidencia real.
- El bloqueo de integracion real sale cuando `Go2W` y `D1` funcionen bajo el contrato HRI fijado.
