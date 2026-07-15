# Roadmap maestro del TFG

## Fecha de corte

Estado reconciliado con el arbol de trabajo y la evidencia local el
**2026-07-14**. El entorno canonico es Ubuntu nativo con ROS2 Humble y
CycloneDDS. Este documento describe estado de software y readiness; no declara
una validacion fisica que no exista.

## Fase actual

**Pre-laboratorio: HRI offline y simulacion disponibles; Go2 real en
observacion read-only; movimiento, parada fisica, mapa, DDS de campo, SDK2 y D1
pendientes de validacion presencial.**

La entrada operativa es el Centro de Control. El modo `HARDWARE_SAFE_LAB`
observa y permite parada software, pero no autoriza navegacion ni movimiento.
La red de laboratorio solo se inspecciona de forma no mutante: los preflights y
smokes de readiness no publican control al robot.

## Estado por bloque

| Bloque | Estado actual | Limite que sigue vigente |
| --- | --- | --- |
| HRI, reglas, grafo y `SafetySupervisor` | Implementado y verificable offline | La ejecucion sigue bajo parser, grafo, supervisor y `TaskManager` |
| Modelo local v8 | `guarded_operational`, reglas primero | Proponente no actuante; no hay promocion estricta ni PASS final |
| Evaluacion v8 | 81/83 casos, schema 100 %, seguridad 100 %, 0 inestables | Es regresion consumida sobre 83 casos, no generalizacion universal |
| ASR/TTS | Rutas locales `faster-whisper` y Piper preparadas | Confirmar disponibilidad del host antes de la sesion; no descargar modelos en runtime |
| Camara Go2 | Bridge 2D read-only con salud y timestamp de recepcion | Sin calibracion, `CameraInfo`, TF y sincronizacion no produce objetivo 3D ni habilita movimiento |
| Gate offline | Gate de release y contratos versionados, incluido informe v2 | Un PASS offline no es PASS fisico |
| Go2 bridge | Backend SDK2 fail-closed implementado; default `dry_run` | Sin envio SDK2 real validado; requiere gates presenciales y command-set aprobado |
| DDS y red de laboratorio | Configuracion/preflight de Ubuntu preparada | Discovery y telemetria de campo aun no homologados |
| Parada y movimiento | Barreras software, allowlist, anti-replay y auditoria implementadas | Parada fisica/vendor, latencia y micro-movimiento no validados |
| Mapa/localizacion | Guards y contratos offline preparados | Mapa real, geofence medido y localizacion estable pendientes |
| D1 | Interfaces y bloqueos documentados | Bridge D1/MoveIt real no validado |

## Fases

### F0. Base Ubuntu nativa y herramientas

**Estado: disponible para uso local.** Incluye ROS2 Humble, Gazebo/Nav2,
`rosbag2`, doctors, smokes, Centro de Control y rutas de auditoria. La evidencia
de esta fase es local y reproducible; no equivale a hardware homologado.

### F1. HRI y modelo semantico

**Estado: operativo protegido.** `SemanticInterpreter` usa reglas primero; el
modelo local v8 puede proponer candidatos en `guarded_operational` y Gemini es
recuperacion opcional. El backend local debe ser loopback. Ningun backend
semantico puede publicar ROS ni llamar directamente a `TaskManager`.

### F2. Simulacion contractual

**Estado: disponible.** Gazebo/Nav2, objetos y camaras/D1 mock, contratos,
smokes y rosbag permiten validar el flujo HRI sin robot. La simulacion no es
prueba de sensores, red, parada o movimiento fisico.

### F3. Readiness Go2 read-only

**Estado: preparado, no cerrado.** El preflight usa CycloneDDS y conserva la
politica de no publicacion. La ultima evidencia local de static readiness es
`WARN`; el informe de readiness conserva `physical_motion_allowed=false` y
`BLOCKED_PENDING_SUPERVISED_GATES`.

### F4. Validacion presencial Go2

**Estado: pendiente.** Secuencia obligatoria:

1. confirmar interfaz, DDS y observabilidad sin publicar control;
2. identificar firmware, `api_id`, topics y command-set del vendor;
3. validar parada fisica/vendor con supervisor y registrar latencia;
4. registrar rosbag de sensores, estado, TF y parada;
5. revisar el informe `tfg.go2.gate-report.v2` y mantener el movimiento bloqueado
   si falta cualquier gate;
6. solo despues considerar un micro-movimiento acotado.

### F5. Mapa, localizacion y D1

**Estado: pendiente.** Requiere calibracion de camara, TF y sincronizacion,
geofence fisico medido, mapa/localizacion validos y una interfaz D1/MoveIt real
revisada. No se deben presentar como capacidades disponibles por existir sus
contratos o mocks.

## Evidencia fuente

- Modelo y regresion: `var/semantic/postmortem-v8/guarded-regression-current-20260714.json`.
- Activacion: `var/semantic/model_promotion.json` y `var/semantic/local_model.env`.
- Readiness Go2: `var/go2_lab_safe/static_readiness_latest.txt` y los informes
  bajo `var/go2_lab_safe/`.
- Contrato de gates: `config/lab/go2_gate_evidence.schema.json` y
  `scripts/go2_lab_gate_evidence.sh`.

No hay PASS final del laboratorio en esta fecha.
