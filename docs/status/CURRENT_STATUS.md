# Current Status

## Fecha de corte

Estado revisado el **2026-04-17**.

## Resumen ejecutivo

- Fase actual: **stack usable y auditable sin hardware real**.
- Windows esta validado para `dev`, `voice`, `sim` y `release`.
- El runner mock ya cubre campanas base y ampliadas.
- El gateway ya expone metricas y diagnostico.
- El repo ya genera bundles auditables para host y stack.
- El arranque de Ubuntu nativo ya quedo reducido a `tfg-cold-ssh.sh` + `tfg-cold-start-v2.sh`.
- La validacion Linux ya tiene un cierre corto con `doctor_bootstrap_ready.sh`.
- Ubuntu nativo sigue pendiente de pasada manual completa en la maquina objetivo.

## Ya usable

- texto y audio con backend mock,
- campanas mock versionadas,
- `TaskManager` desacoplado mediante `HardwareRuntime`,
- `validate_repo` y `validate_ghcr_release`,
- `inventory_tfg_stack`, `doctor_tfg_host` y `collect_diagnostics`,
- bundles `var/diagnostics/bundles/latest.zip`,
- tutorial completo de Ubuntu 22.04 Desktop nativo,
- guia separada de Windows + WSL2,
- arbol comun separado de `PRIVADO/`.

## No cerrado todavia

- instalacion real de Ubuntu 22.04.5 en dual boot o maquina objetivo equivalente,
- DDS real de laboratorio,
- `run_hw_release.sh`,
- adaptadores reales `Go2W` y `D1`,
- contratos finales externos.
