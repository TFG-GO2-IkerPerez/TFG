# Validacion en laboratorio de las capas de seguridad real (P0-P5)

Checklist turnkey para validar CON el robot lo que ya esta implementado y testeado
offline en este arbol de trabajo. Todo permanece gated: nada se mueve sin pasar
las puertas.
Orden estricto: no avanzar a un paso si el anterior no da OK.

Requisitos previos (gate del contrato `config/lab/go2_real_adapter_contract.json`):
supervisor presente, zona 3x3 m marcada (primer test en subzona central 1.2x1.2 m),
parada fisica probada, rosbag de observabilidad activo, contrato del vendor revisado.
El primer `Move` real esta bloqueado hasta validarlo con el procedimiento y la
interfaz del vendor contra el firmware del robot, conservando evidencia de
`Move` y `StopMove`; ninguna prueba offline ni plantilla sustituye esa
validacion fisica. `HARDWARE_MAPPED_LAB` tambien esta bloqueado hasta validar
presencialmente mapa, localizacion, TF, geofence, parada y adaptador de
navegacion.

## Fase 0 - Solo lectura (sin movimiento)
1. `./scripts/go2_lab_static_readiness.sh --require-pass` -> revisar `summary.txt` (PASS/WARN) y el
   nuevo `webrtc_catalog.json` (catalogo coherente, control no-publicable directo).
2. Confirmar topics de observacion vivos (sportmodestate, lowstate, utlidar) por sus
   nombres reales; comparar con `config/go2/webrtc_topics_catalog.yaml`.
   La captura DDS viva con `record_go2_lab_observability.sh` carga el overlay
   oficial Unitree y exige resolver `unitree_go/msg/LowState` antes de consultar
   topics o iniciar rosbag. Si falla, compilar el workspace Unitree CycloneDDS;
   no sustituir el tipo ni continuar con una captura parcialmente decodificada.
3. NO publicar a ningun topic de control en esta fase.

### Continuidad offline tras la captura

La evidencia read-only se puede reproducir sin el Go2 para desarrollar y probar
consumidores de estado. El launcher valida la bolsa contra el contrato del
adaptador, carga los tipos oficiales Unitree y fuerza loopback y un dominio ROS
aislado:

```bash
./scripts/replay_go2_observability_offline.sh --dry-run
./scripts/replay_go2_observability_offline.sh --domain 231 --rate 1.0
```

No ejecutar el replay en dominio 0 ni con variables de habilitacion real. Una
bolsa valida solo acredita que el consumidor puede decodificar telemetria
historica; no acredita robot presente, frescura, identidad, parada fisica,
localizacion ni permiso de movimiento.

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
7. Con el procedimiento vendor/presencial aprobado, sin abrir aun el Move del
   bridge SDK2, medir la parada FISICA: ejecutar un Move corto y parar; registrar
   requested_ts (audit) y effected_ts (sportmodestate vel~0).
8. Calcular el benchmark: `tools/stop_benchmark.py` sobre los eventos -> exigir
   `false_negatives == 0` y `p95_latency_s` dentro del umbral acordado. Si falla,
   ABORTAR y no habilitar movimiento.

La aprobacion privada del command-set solo se puede generar despues de completar
los pasos 4-8 y conservar evidencia real de `StopMove`, `Move` y firmware. No la
generes como preparacion previa ni uses un informe simulado. Antes de esa fase,
la preparacion de identidad siguiente solo lee un archivo privado con el `sn`
LowState ya observado y un salt privado: no publica ROS, no abre red, no escribe
una aprobacion y no certifica la parada. El archivo de serial contiene exactamente
`[u32,u32]`; nunca pongas esos numeros ni el salt en la linea de comandos.

```bash
./.venv/bin/python tools/go2_command_set_approval.py prepare-identity \
  --lowstate-serial-file /ruta/privada/observed-lowstate-sn.json \
  --identity-salt-file /ruta/privada/go2-identity-salt \
  --identity-required-samples 3 \
  --identity-max-age-s 1.0
```

El resultado solo muestra el pseudonimo canonico y la politica de muestras; los
dos archivos deben ser regulares, de propietario root/operador, y modo `0400` o
`0600`. La herramienta
[`tools/go2_command_set_approval.py`](../../tools/go2_command_set_approval.py) y su
[README](../../tools/go2_command_set_approval.README.md) solo empaquetan y
verifican evidencia ya existente; no observan el robot ni certifican la parada.

Despues de esa evidencia, genera la aprobacion en una ruta privada bajo `var/`
con los valores reales de la sesion. Este ejemplo coincide con `--help`; los
marcadores deben sustituirse por datos y rutas privadas ya verificados:

```bash
export TFG_GO2_COMMAND_SET_APPROVAL_PATH="$PWD/var/go2_lab_safe/approvals/command-set-approval.json"
mkdir -p "$(dirname "$TFG_GO2_COMMAND_SET_APPROVAL_PATH")"
./.venv/bin/python tools/go2_command_set_approval.py generate \
  --allowlist config/go2/action_allowlist.yaml \
  --output "$TFG_GO2_COMMAND_SET_APPROVAL_PATH" \
  --approval-id <approval-id> \
  --approved-by <operator-id> \
  --command-set <verified-command-set-id> \
  --stopmove-api-id <verified-stopmove-api-id> \
  --move-api-id <verified-move-api-id> \
  --profile micro_lab \
  --firmware <verified-firmware> \
  --lowstate-serial-file <private-observed-lowstate-sn-json-file> \
  --identity-salt-file <private-identity-salt-file> \
  --identity-required-samples <2-100> \
  --identity-max-age-s <positive-seconds> \
  --stopmove-evidence <private-stopmove-evidence-file> \
  --stopmove-confirmed-at <stopmove-confirmed-at-iso8601> \
  --move-evidence <private-move-evidence-file> \
  --move-confirmed-at <move-confirmed-at-iso8601> \
  --valid-for-minutes <1-480> \
  --confirm-human I_APPROVE_THIS_GO2_COMMAND_SET \
  --confirm-stopmove STOPMOVE_1003_CONFIRMED \
  --confirm-bounded-move BOUNDED_MOVE_1008_CONFIRMED
./.venv/bin/python tools/go2_command_set_approval.py verify \
  --allowlist config/go2/action_allowlist.yaml \
  --approval "$TFG_GO2_COMMAND_SET_APPROVAL_PATH" \
  --expected-command-set <verified-command-set-id> \
  --stopmove-api-id <verified-stopmove-api-id> \
  --move-api-id <verified-move-api-id> \
  --profile micro_lab \
  --active-profile micro_lab \
  --lowstate-serial-file <private-observed-lowstate-sn-json-file> \
  --identity-salt-file <private-identity-salt-file>
```

The approval path must be the same absolute path consumed by the runtime and
bridge. Keep the approval, identity, salt and evidence files private; the tool
creates the approval with mode `0600` and refuses unsafe or stale material.

Antes de abrir el backend SDK2, generar y exportar un informe presencial vigente
para el perfil actuante. El comando del bridge lo vuelve a validar y falla
cerrado si falta armado, interfaz, dominio, informe, command-set approval,
autoridad o estado vivo de seguridad. El primer contacto sigue siendo
`HARDWARE_SAFE_LAB` en solo lectura; `HARDWARE_MICRO_LAB` y SDK2 `Move` pertenecen
a una comision supervisada posterior.

### Calibracion de completion fisica y odometria (bloqueante para SDK2 no-StopMove)

Despues de las mediciones reales de parada y antes del preflight SDK2, crear fuera
del repositorio una calibracion privada conforme a
`config/lab/go2_physical_completion_calibration.schema.json`. Debe registrar al
menos 10 muestras de `/utlidar/robot_odom`, los frames medidos `odom`/`base`, el
error de traslacion (maximo 0.10 m), el error yaw (maximo 5 grados), timestamps
alineados, la correlacion por `command_id` exacto y la confirmacion de odometria
terminal cero tras `StopMove`. El identificador del robot es el pseudonimo
salado, nunca un serial LowState.

`config/lab/go2_physical_completion_calibration.template.json` esta versionada
solo como plantilla y contiene `template: true` y `approved: false`: el gate la
rechaza intencionadamente. No guardar una calibracion aprobada, su firma ni su
clave en `config/`, `.env` o control de versiones.

La aprobacion usa HMAC-SHA256 sobre el JSON canonico. El archivo de clave debe
ser privado, regular, modo `0400` o `0600`, y tener al menos 32 bytes. Tras
rellenar y revisar la evidencia de una sesion real, el unico flujo canonico es
`prepare`, `sign` y `verify` de
[`tools/go2_physical_completion_calibration.py`](../../tools/go2_physical_completion_calibration.py).
La herramienta es local y no actuante: no publica ROS, no inicializa SDK2, no
abre red ni ordena movimiento. Configurar estos tres entornos privados antes de
ejecutarla; no incluir sus valores, rutas ni claves en este documento:

```bash
export TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_PATH
export TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_KEY_FILE
export TFG_GO2_PHYSICAL_COMPLETION_EVIDENCE_MANIFEST_PATH

./.venv/bin/python tools/go2_physical_completion_calibration.py prepare \
  --evidence-dir "$TFG_GO2_CALIBRATION_EVIDENCE_DIR" \
  --manifest "$TFG_GO2_PHYSICAL_COMPLETION_EVIDENCE_MANIFEST_PATH" \
  --measurements "$TFG_GO2_CALIBRATION_MEASUREMENTS_PATH" \
  --draft "$TFG_GO2_CALIBRATION_DRAFT_PATH"

./.venv/bin/python tools/go2_physical_completion_calibration.py sign \
  --draft "$TFG_GO2_CALIBRATION_DRAFT_PATH" \
  --manifest "$TFG_GO2_PHYSICAL_COMPLETION_EVIDENCE_MANIFEST_PATH" \
  --measurements "$TFG_GO2_CALIBRATION_MEASUREMENTS_PATH" \
  --key-file "$TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_KEY_FILE" \
  --output "$TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_PATH" \
  --calibration-id "$TFG_GO2_CALIBRATION_ID" \
  --operator "$TFG_GO2_GATE_OPERATOR" \
  --profile micro_lab \
  --robot-identity "$TFG_GO2_ROBOT_IDENTITY" \
  --approved-at "$TFG_GO2_CALIBRATION_APPROVED_AT" \
  --expires-at "$TFG_GO2_CALIBRATION_EXPIRES_AT" \
  --key-id "$TFG_GO2_CALIBRATION_KEY_ID" \
  --confirm-controlled-collection I_CONFIRM_CONTROLLED_PHYSICAL_CALIBRATION_EVIDENCE

./.venv/bin/python tools/go2_physical_completion_calibration.py verify \
  --calibration "$TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_PATH" \
  --manifest "$TFG_GO2_PHYSICAL_COMPLETION_EVIDENCE_MANIFEST_PATH" \
  --key-file "$TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_KEY_FILE" \
  --expected-profile micro_lab \
  --expected-robot-identity "$TFG_GO2_ROBOT_IDENTITY"
```

`prepare` genera un manifiesto y borrador sin aprobar; `sign` requiere
confirmar una recogida fisica controlada y solo entonces produce la calibracion
firmada; `verify` vuelve a calcular la evidencia y valida la firma. La plantilla
versionada siempre tiene `template: true` y `approved: false`; no autoriza
movimiento, aunque se use como entrada de cualquier comando. Solo
`--bridge-preflight` de un perfil actuante consume una calibracion firmada y
verificada. `run_go2_lab_safe_voice.sh`, simulacion y backend mock siguen no
actuantes y no la consumen.

```bash
export TFG_TARGET_MODE=HARDWARE_MICRO_LAB
# Debe ser la NIC detectada y guardada para este host, no un nombre heredado.
export TFG_GO2_INTERFACE="${TFG_GO2_INTERFACE:?Configura la interfaz Go2 en ~/.config/tfg/ros_lab.env}"
# Ruta del informe presencial generado para esta sesion y perfil.
export TFG_GO2_GATE_REPORT_PATH="/ruta/absoluta/al/report_latest.json"
# Ruta privada del artefacto aprobado despues de la evidencia fisica anterior.
export TFG_GO2_COMMAND_SET_APPROVAL_PATH="$PWD/var/go2_lab_safe/approvals/command-set-approval.json"
# Archivo privado 0400 o 0600 con al menos 32 bytes. Nunca pongas bytes de
# clave en este documento, en .env ni en la linea de comandos.
export TFG_GO2_AUTHORITY_KEY_FILE="/ruta/privada/go2/authority.key"
export TFG_GO2_AUTHORITY_KEY_ID="<key-id>"
export TFG_GO2_AUTHORITY_KEY_VERSION="<key-version>"
export TFG_GO2_AUTHORITY_PRODUCER_ID="<producer-id>"
# Para rotacion/verificacion, configura ademas el keyring privado validado. No
# sustituye la clave firmante anterior, que usa tambien la atestacion local.
export TFG_GO2_AUTHORITY_KEYRING_FILE="/ruta/privada/go2/authority-keyring.json"
# La calibracion privada ya firmada es obligatoria para SDK2 no-StopMove.
export TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_PATH
export TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_KEY_FILE
export TFG_GO2_PHYSICAL_COMPLETION_EVIDENCE_MANIFEST_PATH
# Obligatorio primero: solo lee configuracion/evidencia local. No carga ROS,
# no inicializa SDK2 y no abre ningun canal hacia el robot.
./scripts/go2_lab_day.sh bridge-preflight \
  --target-mode "$TFG_TARGET_MODE" \
  --interface "$TFG_GO2_INTERFACE" \
  --domain 0 --gate-report "$TFG_GO2_GATE_REPORT_PATH"

# Solo cuando el preflight anterior termine con todos los checks en PASS:
./scripts/run_go2_command_bridge.sh --sdk2 --armed \
  --interface "$TFG_GO2_INTERFACE" \
  --domain 0 --gate-report "$TFG_GO2_GATE_REPORT_PATH"
```

El preflight vuelve a calcular el sello canonico del informe v2 y los SHA-256
de cada evidencia referenciada, exige una clave firmante privada activa dentro
del keyring aceptado, prueba localmente firma/verificacion de telemetria y
`motion_safety`, y revalida la aprobacion, allowlist, firmware e identidad.
Ninguna de esas comprobaciones publica ROS ni demuestra el robot conectado.

La preparacion no habilita SDK2. La comision actuante sigue bloqueada hasta que
el consumidor valide el artefacto v2, use el mismo salt y compare muestras
LowState frescas con el pseudonimo aprobado durante el numero de muestras
sellado. No se debe convertir ningun fallo de identidad en `WARN` ni sustituir
estas comprobaciones por un identificador inventado.

No ejecutar este comando hasta completar los pasos de solo lectura, parada,
evidencia de firmware y aprobacion privada de esta guia. El bridge SDK2 solo
acepta `StopMove` y `Move` bounded; no valida por si mismo que el firmware,
`api_id`, topicos o latencia fisica sean correctos. Un estado
`dispatched_unconfirmed` solo acredita el despacho aceptado por SDK2; no
equivale a llegada, parada ni finalizacion fisica del Go2.
El informe debe coincidir con el perfil, dejar la publicacion de control
deshabilitada y tener `generated_at` de hasta 15 minutos; la aprobacion debe
estar vigente y coincidir con allowlist, command-set, firmware, `StopMove`/`Move`
e identidad. El preflight estatico comprueba la forma `lowstate-u32`, pero no
acredita una coincidencia con hardware. El bridge tambien exige una muestra
fresca y compatible de
`/tfg/go2/motion_safety_state` con `movement_allowed=true` y sin razones de
bloqueo; `GET /api/runtime/motion-safety` sirve para observarlo, no para
habilitarlo. Superar estas precondiciones solo permite una comision supervisada,
no certifica el laboratorio ni sustituye la parada fisica/vendor.

`StopMove` es la unica excepcion que puede viajar sin firma de autoridad dentro
del bridge y conserva prioridad sobre `Move`. Eso permite frenar el canal
software cuando falta la autoridad, pero no convierte el comando en un E-stop
fisico certificado: la parada fisica/vendor sigue pendiente de validacion de
campo y debe estar accesible durante toda la sesion.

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
    Confirmar tambien que el snapshot publicado en
    `/tfg/go2/motion_safety_state` y `GET /api/runtime/motion-safety` informa
    las mismas razones de bloqueo; esa API es observabilidad, no habilitacion.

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

Las capas P0-P5 ya estan versionadas en este arbol de trabajo y validadas offline. Si todo da OK
con el robot, el siguiente paso no es mergear una rama: es registrar la evidencia
presencial, actualizar el contrato real del Go2/D1 con los `api_id`, topics y
umbrales confirmados, y entonces habilitar progresivamente los perfiles
`HARDWARE_MICRO_LAB` y `HARDWARE_MAPPED_LAB` con flags explicitos. Antes de cada
habilitacion: re-correr la suite completa (`pytest -q`), los smokes en vivo y este
checklist con rosbag.

El objetivo inmediato antes de cualquier habilitacion es completar la calibracion
fisica y el primer contacto con el robot, con operador presente y parada de
emergencia fisica accesible. Ninguna evidencia offline, plantilla o resultado de
preflight sustituye esa condicion.
