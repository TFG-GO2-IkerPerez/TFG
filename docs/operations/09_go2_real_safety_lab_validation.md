# Validacion en laboratorio de las capas de seguridad real (P0-P5)

Checklist turnkey para validar CON el robot lo que ya esta implementado y testeado
offline en `main`. Todo permanece gated: nada se mueve sin pasar las puertas.
Orden estricto: no avanzar a un paso si el anterior no da OK.

Requisitos previos (gate del contrato `config/lab/go2_real_adapter_contract.json`):
supervisor presente, zona 3x3 m marcada (primer test en subzona central 1.2x1.2 m),
parada fisica probada, rosbag de observabilidad activo, contrato del vendor revisado.

## Fase 0 - Solo lectura (sin movimiento)
1. `./scripts/go2_lab_static_readiness.sh` -> revisar `summary.txt` (PASS/WARN) y el
   nuevo `webrtc_catalog.json` (catalogo coherente, control no-publicable directo).
2. Confirmar topics de observacion vivos (sportmodestate, lowstate, utlidar) por sus
   nombres reales; comparar con `config/go2/webrtc_topics_catalog.yaml`.
3. NO publicar a ningun topic de control en esta fase.

## Fase 1 - Pinear el command-set real (P0, critico)
4. Con el SDK/vendor del robot, CONFIRMAR los `api_id` reales del firmware. Verificar
   que `StopMove=1003` y `Move=1008` coinciden; anotar el resto.
5. Si difieren, ajustar `config/go2/action_allowlist.yaml` (`command_set.api_ids`) y
   dejar `verify_on_robot: true` hasta reconfirmar. La logica de parada NO depende del
   numero (enruta por nombre), pero el bridge si.

## Fase 2 - Parada fisica fiable (P0, bloqueante)
6. Con `TFG_TARGET_MODE=HARDWARE_MICRO_LAB` y transporte `audit_log`, lanzar varias
   ordenes de `stop`/emergencia; comprobar en el log de auditoria que cada una sale
   como `StopMove` (`vendor_routing.api_name == StopMove`), nunca `Move(0,0,0)`.
7. Activar el bridge supervisado y medir la parada FISICA: ejecutar un Move corto y
   parar; registrar requested_ts (audit) y effected_ts (sportmodestate vel~0).
8. Calcular el benchmark: `tools/stop_benchmark.py` sobre los eventos -> exigir
   `false_negatives == 0` y `p95_latency_s` dentro del umbral acordado. Si falla,
   ABORTAR y no habilitar movimiento.

## Fase 3 - Micro-movimiento capado (P0/P1)
9. `move_relative_safe(dx,dy,dyaw)` en subzona 1.2x1.2 m: verificar clamp por perfil
   (no excede `relative_limits`) y `stop_after`.
10. Verificar allowlist: una accion fuera de perfil o una acrobacia (`hard_blocked`)
    debe rechazarse en real.
11. Armar el gate de freshness (`TFG_GO2_REQUIRE_FRESH_ODOM=1` + proveedor de odom
    real): tapar/cortar odom -> el Move se bloquea, el StopMove sigue funcionando.

## Fase 4 - Arbitraje y estado (P1/P4/P5)
12. twist_mux real (`config/go2/twist_mux_go2.yaml`): comprobar prioridades
    (emergency gana) y dead-man (al dejar de publicar una fuente, deja de mandar).
13. Obstacle interlock: acercar un obstaculo frontal -> avance bloqueado y LATCHED;
    retirar obstaculo -> sigue bloqueado hasta acknowledge explicito.
14. Health guard: forzar bateria baja/temperatura alta (o simular el lowstate) ->
    movimiento bloqueado; recuperar + acknowledge para rearmar.
15. Link watchdog: cortar el enlace WebRTC -> StopMove y latch; reconexion + ack para
    rearmar. Rate limiter: rafaga de Move -> throttle; rafaga de StopMove -> pasa.
16. OdomGeofence, MotionModeGate y LocalizationQualityGate: verificar que un movimiento
    que saldria de la zona fisica, un modo de locomocion incorrecto o una localizacion
    degradada bloquean movimiento/navegacion y dejan pasar `StopMove`.

## Fase 5 - SLAM mapeado (P2, solo si todo lo anterior da OK)
17. `Go2SlamAdapter`: mapping/localizacion/navegacion por enum cerrado; verificar que
    los estados (REACHED/NO_PATH/TIMEOUT/GOAL_OCCUPIED) se interpretan bien.
18. Navegacion real mapeada solo con: mapa validado + localizacion estable + geofence
    real + parada probada + rosbag.

## Criterios de aborto (cualquiera -> parar y volver a audit_log)
- Un solo falso-negativo de parada en el benchmark.
- Latencia P95 de parada por encima del umbral.
- Un Move sale como `Move(0,0,0)` en vez de `StopMove`.
- Una acrobacia/accion fuera de perfil no se rechaza.
- Cualquier gate (freshness/interlock/health/link) no bloquea cuando debe.

## Despues de validar

Las capas P0-P5 ya estan versionadas en `main` y validadas offline. Si todo da OK
con el robot, el siguiente paso no es mergear una rama: es registrar la evidencia
presencial, actualizar el contrato real del Go2/D1 con los `api_id`, topics y
umbrales confirmados, y entonces habilitar progresivamente los perfiles
`HARDWARE_MICRO_LAB` y `HARDWARE_MAPPED_LAB` con flags explicitos. Antes de cada
habilitacion: re-correr la suite completa (`pytest -q`), los smokes en vivo y este
checklist con rosbag.
