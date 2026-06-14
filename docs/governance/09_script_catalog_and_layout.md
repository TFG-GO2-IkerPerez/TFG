# Catalogo y layout de scripts

## Diagnostico

El repo tiene mas de cien scripts en `scripts/`. Esto no es un fallo funcional:
es consecuencia de haber priorizado reproducibilidad, cold start, smokes,
doctors, laboratorio y simulacion. El riesgo real no es el numero de scripts,
sino mover rutas publicas sin compatibilidad.

## Decision

Los entrypoints publicos permanecen en `scripts/` hasta que exista una
migracion por wrappers. La limpieza profesional se hace por fases:

1. documentar familias y comandos estables,
2. validar que cada script tenga una finalidad clara,
3. mover solo utilidades internas a subcarpetas,
4. conservar wrappers para rutas historicas,
5. validar sintaxis con `scripts/audit_script_syntax.sh` y, en Windows,
   `scripts/audit_script_syntax.ps1`,
6. retirar rutas antiguas solo tras un ciclo completo de validacion.

## Entry points que no se deben romper

- `scripts/tfg_control_center.sh` (entrada canonica: UI principal del producto)
- `scripts/tfg_ubuntu_workstation.sh`
- `scripts/run_voice_nav2_demo.sh`
- `scripts/stop_voice_nav2_demo.sh`
- `scripts/smoke_nav2_safety_layers.sh` (verifica la cadena fail-closed `/cmd_vel_safe` + keepout)
- `scripts/go2_lab_day.sh`
- `scripts/run_go2_lab_safe_voice.sh`
- `scripts/validate_hri_offline_release.sh`
- `scripts/install_v2_visualizacion_desktop.sh`
- `scripts/preflight_go2_ethernet.sh`
- `scripts/go2_lab_static_readiness.sh`
- `scripts/doctor_bootstrap_ready.sh`

## Politica de ramas

Estado actual operativo:

- rama canonica: `main`,
- ramas de trabajo: `feat/*`, `docs/*`, `hotfix/*`, `release/*`,
- remoto oficial: `origin`,
- no usar `reset --hard` ni force-push para limpiar historial de trabajo,
- commits pequenos y auditables,
- cada cierre de fase debe incluir validacion y evidencia.

Flujo recomendado:

1. crear una rama corta desde `main`,
2. validar con smokes/gates,
3. hacer commit con mensaje explicito,
4. push a `origin/<rama>`,
5. abrir PR hacia `main`,
6. fusionar con merge commit o rebase para preservar historial util.

## Futura reorganizacion fisica

Propuesta de destino cuando se haga el refactor:

```text
scripts/
  run_*.sh                         # wrappers publicos
  stop_*.sh                        # wrappers publicos
  validate_*.sh                    # gates publicos
  smoke_*.sh                       # smokes publicos
  bootstrap/
  doctor/
  go2/
  simulation/
  hri/
  ros/
  windows/
  lib/
```

La fase actual no mueve fisicamente esos archivos porque la prioridad es
mantener estable la demo sin robot y la preparacion de laboratorio.
