# Desarrollado frente a pendiente

## Desarrollado

- base Docker y build local,
- validacion Windows para `dev`, `voice`, `sim` y `release`,
- gateway HTTP de voz,
- parser por reglas,
- supervisor de seguridad,
- `TaskManager`,
- runtime mock y orquestacion mock,
- campanas mock versionadas,
- trazabilidad de audios y eventos,
- metricas y diagnostico del gateway,
- bundle de diagnostico e inventario del stack,
- publicacion y consumo de imagenes GHCR,
- runbook DDS y tooling de CycloneDDS para Ubuntu,
- Ubuntu 22.04 nativo validado para ROS2 Humble, Gazebo, Nav2, MoveIt, ArUco y
  `rosbag2`,
- asistente HRI generalista con grafo cerrado, ontologia, affordances,
  contingencias y perfiles sim-to-real,
- handoff de dialogo a runtime con confirmacion y anti-replay,
- JSON Schema del frame semantico, lifecycle acotado de sesiones y corpus
  offline de lenguaje no experto,
- Piper local con fallback textual en la interfaz,
- Centro de Control como UI canonica para simulacion, modo Go2 seguro y panel
  tecnico,
- gate agregado `validate_hri_offline_release.sh` con logs y evidencia JSON/TXT,
- capas Go2 reales P0-P5 integradas en `main` como software offline/gated:
  `StopMove`, allowlist por perfil, dedupe, freshness, `twist_mux`, micro-move
  capado, interlock, `Go2SlamAdapter`, percepcion como observacion,
  `MotionSafetyGate`, health/link/rate guards y bridge supervisado sin publicacion
  peligrosa por defecto,
- catalogo cerrado de gestos Go2 cruzado contra el `action_allowlist`, diagnostico
  offline read-only de salud/enlace y matriz de confusion de percepcion como
  herramientas previas de laboratorio sin publicacion de control.

## Pendiente

- ejecucion fisica de `run_hw_release` con robot real,
- publisher real del bridge Go2 y bridge real D1/MoveIt,
- contratos finales con vision y sistemas externos,
- validacion fisica de parada real, micro-movimientos y mapa pequeno de
  laboratorio,
- evaluacion supervisada con usuarios no expertos,
- integracion de cualquier capa Go2 real adicional solo despues de auditoria,
  pruebas offline y revision presencial de seguridad.
