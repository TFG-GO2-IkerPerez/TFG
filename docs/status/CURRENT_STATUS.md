# Current Status

## Fecha de corte

Estado revisado el **2026-04-16**.

## Resumen ejecutivo

- Fase actual: **stack usable y auditable sin hardware real**.
- Windows queda validado para `dev`, `voice`, `sim` y `release`.
- La validacion mock ya cubre campañas versionadas, actividad persistida, metricas y bundle de diagnostico.
- `validate_ghcr_release` ya valida la imagen publicada sin depender de build local.
- Ubuntu 22.04 nativo ya tiene bootstrap, tutorial, doctor e inventario preparados en el repo.

## Ya usable

- texto y audio con backend mock
- campañas mock versionadas
- `TaskManager` desacoplado mediante `HardwareRuntime`
- `validate_repo`, `validate_mock_campaigns` y `validate_ghcr_release`
- `inventory_tfg_stack`, `doctor_tfg_host` y `collect_diagnostics`
- bundle `var/diagnostics/bundles/latest.zip`
- guias completas para Windows + WSL2 y Ubuntu 22.04 nativo

## Pendiente de cierre real

- instalacion real de Ubuntu 22.04.5 en dual boot
- DDS real de laboratorio
- `run_hw_release.sh` en host Ubuntu nativo
- adaptadores reales `Go2W` y `D1`
- contratos finales externos
