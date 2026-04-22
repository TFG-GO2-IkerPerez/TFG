# Roadmap maestro del TFG

## Fecha de corte

Estado revisado el **2026-04-23**.

## Resumen ejecutivo honesto

- Windows ya esta validado para `dev`, `voice`, `sim` y `release`.
- El bloqueo Git del repo oficial quedo cerrado; el diff material entre ramas oficiales ya es gobernable.
- El simulador oficial inmediato sigue siendo el stack mock contractual.
- El runner mock ya no es base minima: ahora existen campanas versionadas, metricas, diagnostico y bundle.
- Ubuntu 22.04 nativo ya no esta solo "preparado": la primera ola estable del host personal queda cerrada con ROS base, Gazebo, `rosbag2`, doctors y bundle.
- `hw-release`, `Go2W` y `D1` siguen fuera de cierre hasta prueba fisica.

## Fase actual

Fase actual: **host Ubuntu nativo cerrado como workstation ROS base, sin hardware real**.

Esto significa:

- el flujo HRI temprano ya es repetible;
- el stack produce campanas mock, metricas y bundles;
- el cierre serio inmediato del host nativo ya esta hecho;
- el siguiente cierre serio esta en laboratorio, DDS real y robot.

## Matriz por host

| Host | `dev` | `voice` | `sim` | `release` | `hw` |
| --- | --- | --- | --- | --- | --- |
| Windows | Validado | Validado | Validado | Validado | No homologado |
| Ubuntu 22.04 nativo | Validado base | Validado base | Validado base | Preparado por scripts | Pendiente de validacion real |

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
  - campanas `baseline_contract`, `voice_text_smoke`, `voice_audio_smoke`, `safety_confirmation`, `state_regression`, `mock_end_to_end`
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
- Evidencia: promocion oficial saneada y diff material controlado entre ramas oficiales.

### F5. Ubuntu nativo, ROS base y host visual

- Estado: **cerrada para uso base**
- Ya implementado:
  - `scripts/usb/tfg-cold-ssh.sh`
  - `scripts/usb/tfg-cold-start-v2.sh`
  - `bootstrap_native_tfg.sh`
  - `update_host_repos.sh`
  - `source_ros_env.sh`
  - `doctor_bootstrap_ready.sh`
  - `rosbag_record.sh`
  - `rosbag_info.sh`
  - `rosbag_play.sh`
  - tutorial `10_Ubuntu_22_04_Desktop_nativo.md`
  - guia `13_ROS2_Gazebo_rosbag.md`
- Sigue pendiente:
  - preflight DDS real en red de laboratorio
  - validacion de GUI local y simulacion ampliada en la maquina final de laboratorio

### F6. Adaptadores reales `Go2W` y `D1`

- Estado: **pendiente**
- Condicion de entrada: Ubuntu nativo ya validado y laboratorio real disponible.

### F7. Contratos finales externos

- Estado: **pendiente**
- Condicion de entrada: adaptadores reales minimos funcionando.

### F8. Simulacion ampliada y herramientas de robotica

- Estado: **preparada por scripts, pendiente de validacion en host**
- Alcance previsto:
  - `nav2` para planificar y ejecutar rutas sobre mapa
  - `MoveIt` para agarre basico y posicionamiento del brazo
  - `Aruco` para percepcion simplificada mediante marcadores visuales
  - `slam-toolbox`
- Ya preparado:
  - `bootstrap_ubuntu_robotics_tools.sh`
  - `doctor_ubuntu_robotics_tools.sh`
  - `smoke_ubuntu_gui_local.sh`
  - `smoke_nav2_sim.sh`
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
- guia diaria de ROS, Gazebo y `rosbag2`
- estrategia host clara:
  - Windows para mock y release
  - Ubuntu nativo para ROS grafico, Gazebo, `rosbag2` y laboratorio

## Que no esta cerrado todavia

- DDS real en red de laboratorio
- `run_hw_release.sh`
- adaptadores reales `Go2W` y `D1`
- evidencia fisica de robot

## Orden de trabajo recomendado

1. seguir iterando en Windows con campanas mock y bundles,
2. mantener la Ubuntu nativa con `update_host_repos.sh` y `doctor_bootstrap_ready.sh`,
3. validar localmente `rviz2`, `gazebo/gz` y `rosbag2`,
4. abrir despues la fase `nav2 + MoveIt + ArUco`,
5. llevar luego el stack a DDS real, `hw-release` y adaptadores reales.
