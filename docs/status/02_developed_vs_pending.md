# Desarrollado frente a pendiente

## Desarrollado

- base Docker y build local,
- validación Windows para `dev`, `voice`, `sim` y `release`,
- gateway HTTP de voz,
- parser por reglas,
- supervisor de seguridad,
- `TaskManager`,
- runtime mock y orquestación mock,
- campañas mock versionadas,
- trazabilidad de audios y eventos,
- métricas y diagnóstico del gateway,
- bundle de diagnóstico e inventario del stack,
- publicación y consumo de imágenes GHCR,
- runbook DDS y tooling de CycloneDDS para Ubuntu.
- Ubuntu 22.04 nativo validado para ROS2 Humble, Gazebo, Nav2, MoveIt, ArUco y `rosbag2`,
- asistente HRI generalista con grafo cerrado, ontologia, affordances, contingencias y perfiles sim-to-real,
- handoff dialogo a runtime con confirmacion y anti-replay,
- JSON Schema del frame semantico, lifecycle acotado de sesiones y corpus offline de lenguaje no experto,
- Piper local con fallback textual en la interfaz,
- gate agregado `validate_hri_offline_release.sh` con logs y evidencia JSON/TXT.

## Pendiente

- `run_hw_release` con robot real,
- bridges reales de `Go2W` y `D1`,
- contratos finales con visión y sistemas externos,
- validacion fisica de parada real, micro-movimientos y mapa pequeno de laboratorio,
- evaluacion supervisada con usuarios no expertos.
