# Desarrollado frente a pendiente

## Desarrollado

- Ubuntu nativo como entorno canonico para ROS2 Humble, Gazebo/Nav2, `rosbag2`,
  voz y validacion local.
- Centro de Control, contratos HRI, grafo cerrado, `SafetySupervisor`,
  confirmaciones, anti-replay y estado de ejecucion.
- `SemanticInterpreter` no actuante: reglas primero, modelo local v8 protegido
  y recuperacion opcional local/Gemini con fallback seguro.
- Regresion v8 de 83 casos: 81 pasados, schema 100 %, invariantes de seguridad
  100 %, rechazo seguro 100 % en sus casos y 0 inestables. El resultado habilita
  `guarded_operational`, no una promocion estricta.
- ASR local `faster-whisper` y TTS local Piper como rutas operativas preparadas;
  el runtime no descarga modelos y conserva texto si Piper no esta disponible.
- Camara frontal Go2 2D read-only, con health y timestamp de recepcion, sin
  inventar calibracion ni TF.
- Gates offline, auditoria, contratos de red no mutante y gate report
  `tfg.go2.gate-report.v2`.
- Bridge Go2 con default `dry_run`, backend SDK2 fail-closed, allowlist cerrada
  para `StopMove` y `Move` bounded, freshness, autoridad, anti-replay y
  auditoria.

## Pendiente

- Confirmar en laboratorio el robot, interfaz Ethernet, DDS/discovery y
  telemetria real.
- Validar firmware, `api_id`, topics, command-set y canal SDK2 real.
- Validar parada fisica/vendor, latencia y rosbag con supervisor.
- Validar sensores y camara; completar `CameraInfo`, calibracion, TF y
  sincronizacion antes de cualquier uso 3D.
- Medir y fijar zona/geofence y mapa/localizacion real.
- Validar micro-movimientos solo despues de todos los gates.
- Validar bridge D1/MoveIt real y contratos externos.
- Evaluar el asistente con usuarios no expertos.

El software implementado, un informe v2 valido, un readiness `PASS` offline o
un smoke en `dry_run` no demuestran que el robot real se detenga ni autorizan
movimiento.
