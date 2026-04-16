# Roadmap maestro del TFG

## Fecha de corte

Estado revisado el **2026-04-16**.

## Resumen ejecutivo honesto

- Windows ya esta validado para `dev`, `voice`, `sim` y `release`.
- El modelo de promocion oficial queda estabilizado y sin bloqueo Git activo.
- El simulador contractual inmediato sigue siendo el stack mock contractual.
- El runner mock ya no es una minima smoke: ahora existen campañas versionadas, metricas, diagnostico y bundle.
- Ubuntu 22.04 nativo ya tiene bootstrap, doctor, inventario y bundle preparados en el repo, pero sigue pendiente su ejecucion real en un host nativo.
- `hw-release`, `Go2W` y `D1` siguen fuera de cierre hasta prueba fisica.

## Fase actual

Fase actual: **stack usable y auditable sin hardware real**.

Esto significa:

- el flujo HRI temprano ya es repetible;
- el stack produce campañas mock, metricas y bundles;
- el siguiente cierre serio ya no esta en Git;
- el siguiente cierre serio esta en Ubuntu nativo y laboratorio real.

## Matriz por host

| Host | `dev` | `voice` | `sim` | `release` | `hw` |
| --- | --- | --- | --- | --- | --- |
| Windows | Validado | Validado | Validado | Validado | No homologado |
| Ubuntu 22.04 nativo | Preparado por scripts | Preparado por scripts | Preparado por scripts | Preparado por scripts | Pendiente de validacion real |

## Fases reales

### F0. Base Docker, GHCR y wrappers

- Estado: **completada**
- Evidencia: `validate_repo`, `validate_ghcr_release`, login GHCR correcto, imagenes locales y publicadas.

### F1. Flujo HRI temprano

- Estado: **usable**
- Evidencia: parser, supervisor, `TaskManager`, gateway de texto y audio, tests en verde.

### F2. Simulador contractual inmediato

- Estado: **usable y ampliado**
- Ya implementado:
  - campañas `baseline_contract`, `voice_text_smoke`, `voice_audio_smoke`, `safety_confirmation`, `state_regression`, `mock_end_to_end`
  - informes `var/mock_reports/latest.json`
  - validacion de `command_log.jsonl`
  - validacion de actividad persistida
- Sigue pendiente:
  - ampliar dataset de prompts reales si hace falta
  - usarlo contra futuros backends reales sin romper contrato

### F3. Release consumible

- Estado: **usable**
- Evidencia: GHCR publico e interno, `validate_ghcr_release` y consumo desde host limpio.

### F4. Higiene Git y promocion oficial

- Estado: **cerrada**
- Evidencia: ramas oficiales protegidas, promocion por `promote/*` y diff material limpio antes de la siguiente iteracion funcional.

### F5. Ubuntu nativo, DDS y host visual

- Estado: **preparado en repo, pendiente en host real**
- Ya implementado:
  - `check_ubuntu_prereqs.sh`
  - `bootstrap_ubuntu_host.sh`
  - `bootstrap_ubuntu_tfg.sh`
  - `doctor_ubuntu_host.sh`
  - `collect_ubuntu_audit_bundle.sh`
  - tutorial `10_Ubuntu_22_04_Desktop_nativo.md`
- Sigue pendiente:
  - instalar Ubuntu 22.04.5 Desktop amd64 en dual boot
  - ejecutar bootstrap y preflight DDS en la maquina nativa

### F6. Adaptadores reales `Go2W` y `D1`

- Estado: **pendiente**
- Condicion de entrada: Ubuntu nativo ya validado y laboratorio real disponible.

### F7. Contratos finales externos

- Estado: **pendiente**
- Condicion de entrada: adaptadores reales minimos funcionando.

### F8. Simulacion avanzada `Gazebo/MoveIt`

- Estado: **pendiente**
- Decision editorial cerrada: es la ruta prioritaria para simulacion avanzada y visual.
- Politica de host: esta fase se hara en Ubuntu nativo, no en Windows como camino principal.

### F9. Observabilidad y evidencia para memoria

- Estado: **base profesional ya implementada, no madura del todo**
- Ya implementado:
  - `run_id`
  - `command_id`
  - `mode`
  - duraciones por etapa
  - `/api/metrics`
  - `/api/diagnostics/summary`
  - `/api/diagnostics/bundle/latest`
  - `inventory_tfg_stack`
  - `doctor_tfg_host`
  - `collect_diagnostics`
- Sigue pendiente:
  - decidir si mas adelante conviene Prometheus real
  - ampliar metricas si aparecen nuevos backends o hardware

## Que se puede usar ya

- `validate_repo` en Windows
- `validate_mock_campaigns` en Windows
- `collect_diagnostics` y `doctor_tfg_host`
- bundles `latest.zip`
- tutorial Ubuntu completo
- estrategia host clara:
  - Windows para mock y release
  - Ubuntu nativo para ROS grafico, Gazebo, MoveIt y laboratorio

## Que no esta cerrado todavia

- instalacion real de Ubuntu 22.04 nativo en la maquina objetivo
- DDS real en red de laboratorio
- `run_hw_release.sh`
- adaptadores reales `Go2W` y `D1`
- evidencia fisica de robot

## Orden de trabajo recomendado

1. seguir iterando en Windows con campañas mock y bundles,
2. instalar Ubuntu 22.04 nativo en dual boot,
3. ejecutar bootstrap y doctor en Ubuntu,
4. validar DDS y camino grafico en Ubuntu,
5. abrir despues `hw-release` y adaptadores reales.
