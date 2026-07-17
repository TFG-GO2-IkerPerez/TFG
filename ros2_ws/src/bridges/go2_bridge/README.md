# go2_bridge

## Propósito

Encapsular `unitree_sdk2` y exponer acciones seguras del Go2W.

## Dependencias

- `unitree_sdk2`
- `unitree_ros2` o wrapper equivalente validado
- `pointcloud_to_laserscan` para proyectar `/utlidar/cloud` al scan de seguridad

## Entradas y salidas

- entrada: comandos de locomoción de alto nivel
- salida: órdenes concretas al Go2W y estado del robot

## Adaptador de telemetria real

`go2_telemetry_adapter` consume tipos ROS reales y solo publica datos validados:

- `/lowstate` (`unitree_go/msg/LowState`) -> `/tfg/go2/health`
- `/sportmodestate` (`unitree_go/msg/SportModeState`) ->
  `/tfg/go2/motion_mode`
- `/utlidar/robot_odom` (`nav_msgs/msg/Odometry`) -> `/tfg/go2/odom`
- `/utlidar/cloud` (`sensor_msgs/msg/PointCloud2`) ->
  `/tfg/go2/safety_scan`, mediante `pointcloud_to_laserscan`

Los topics de origen y destino son parametros de launch. Bateria, estado BMS,
temperaturas y perdida de motores se validan antes de producir salud. Solo los
modos Sport documentados `idle`, `balanceStand` y `locomotion`, sin
`error_code`, normalizan el controlador activo a `ai`; los demas publican modo
nulo y bloquean movimiento. Odometria no finita no se retransmite.

El launch no sintetiza valores si falta una dependencia o un topic. Si
`pointcloud_to_laserscan` no arranca o no recibe nube, no aparece scan y
`LiveMotionSafetyState` conserva `scan_not_seen`/`scan_not_fresh`. La banda
vertical por defecto es conservadora (`-0.30..0.30 m` en el frame de la nube) y
debe ajustarse con geometria medida si se usa otro frame:

```bash
sudo apt install ros-humble-pointcloud-to-laserscan
source /opt/ros/humble/setup.bash
source ~/unitree_ros2/setup.sh
cd /home/tfgold/TFG/TFG/ros2_ws
colcon build --symlink-install --packages-select go2_bridge task_manager
source install/setup.bash
ros2 launch go2_bridge go2_telemetry_adapter.launch.py
```

En otra terminal, el consumidor explicito es:

```bash
source /opt/ros/humble/setup.bash
source ~/unitree_ros2/setup.sh
source /home/tfgold/TFG/TFG/ros2_ws/install/setup.bash
TFG_TARGET_MODE=HARDWARE_MICRO_LAB ros2 run task_manager voice_orchestrator \
  --ros-args -p scan_topic:=/tfg/go2/safety_scan \
  -p odom_topic:=/tfg/go2/odom
```

## Nodo ROS2 de comandos

El entry point `go2_command_bridge` recibe comandos exclusivamente por
`/tfg/go2/high_level_command` (`std_msgs/String`) y consume, en solo lectura,
`/tfg/go2/motion_safety_state` para revalidar sensores vivos en el ultimo salto.
Publica JSON de estado en
`/tfg/go2/command_bridge/status` y auditoria en
`/tfg/go2/command_bridge/audit`.

Por defecto usa `TFG_GO2_BRIDGE_BACKEND=dry_run`: valida, planifica y audita sin
abrir canales ni tocar hardware. Tambien existe `unimplemented`, que conserva el
fallo explicito del stub. El launcher recomendado permanece en dry-run sin
argumentos. El primer contacto de laboratorio permanece en
`HARDWARE_SAFE_LAB` read-only; el backend SDK2 y `Move` son para una comision
supervisada posterior. El backend real exige una invocacion deliberada, un
informe presencial vigente, una aprobacion privada del command-set, autoridad
de firma/verificacion y estado vivo de seguridad. Consulta el contrato de la
[herramienta de aprobacion](../../../../tools/go2_command_set_approval.README.md)
antes de preparar una sesion:

```bash
./scripts/smoke_go2_command_bridge.sh
./scripts/run_go2_command_bridge.sh

TFG_TARGET_MODE=HARDWARE_MICRO_LAB \
  ./scripts/run_go2_command_bridge.sh --sdk2 --armed \
  --interface eno1 --domain 0 \
  --gate-report var/go2_lab_safe/gate_evidence/report_latest.json
```

Antes de ese arranque deben existir, con valores reales y sin secretos en Git:

- `TFG_GO2_COMMAND_SET_APPROVAL_PATH`, apuntando al artefacto privado generado
  por `tools/go2_command_set_approval.py` solo despues de evidencia real de
  `StopMove`, `Move` y firmware. Su `profiles` debe incluir exactamente el perfil
  activo y el preflight `verify --active-profile ...` debe pasar.
- `TFG_GO2_AUTHORITY_KEY_FILE`, clave activa privada `0400` o `0600` de al menos
  32 bytes para los productores. El launcher SDK2 rechaza
  `TFG_GO2_AUTHORITY_KEY` inline y el runtime no propaga ninguna clave ni ruta de
  clave al subprocess generico `ros2 topic pub`.
- `TFG_GO2_AUTHORITY_KEYRING_FILE`, keyring privado de verificacion con entradas
  cerradas `key_id`, `key_version`, `secret_b64`, `not_before`, `expires_at` y
  `revoked`. Puede conservar claves anteriores durante una rotacion acotada.
- `TFG_GO2_AUTHORITY_KEY_ID`, `TFG_GO2_AUTHORITY_KEY_VERSION` y
  `TFG_GO2_AUTHORITY_PRODUCER_ID`, coherentes con la autoridad que firma los
  envelopes y el estado live. Cada identidad `(key_id, key_version)` debe ser
  unica entre clave activa y keyring.
- `TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_PATH`,
  `TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_KEY_FILE` y
  `TFG_GO2_PHYSICAL_COMPLETION_EVIDENCE_MANIFEST_PATH`, que identifican la
  calibracion fisica firmada, su clave privada y el manifiesto de evidencia
  comprobado por el preflight. La preparacion, firma y verificacion canonicas
  usan `tools/go2_physical_completion_calibration.py prepare`, `sign` y
  `verify`. La plantilla versionada no autoriza movimiento; el flujo de la
  herramienta es local y no actuante.
- `/tfg/go2/motion_safety_state` vivo, fresco, del mismo perfil y con HMAC valido.
  `voice_orchestrator` lo firma con secuencia monotona; un publisher generico,
  payload alterado o firma obsoleta solo puede cerrar el gate, nunca abrirlo.

El launcher `scripts/run_go2_command_bridge.sh --help` solo acepta
`--dry-run`, `--sdk2`, `--armed`, `--interface`, `--domain`, `--gate-report` y
`--help`; la aprobacion, autoridad y seguridad viva se configuran por entorno y
se revalidan localmente antes de cada `Move` y de nuevo al ejecutarlo. El bridge
puede arrancar sin ellas para no perder `StopMove`, pero permanece fail-closed
para movimiento. No generes una aprobacion antes de recoger la evidencia
presencial requerida.

La rotacion usa una nueva clave activa para firmar y mantiene temporalmente la
anterior en el keyring. El retiro se hace con `revoked=true`, vencimiento
`expires_at` o eliminacion de la entrada. El verificador rechaza claves revocadas,
fuera de ventana, desconocidas o duplicadas; no existe fallback a otra clave si
la identidad firmada ha sido retirada.

`sdk2` importa el SDK solo despues de superar los gates, llama
`ChannelFactoryInitialize(domain, interface)`, inicializa `SportClient` y permite
unicamente `StopMove` y `Move` acotado. Las posturas y cualquier otra API,
incluidas acrobacias, permanecen bloqueadas hasta validacion fisica separada.
`StopMove` no depende del armado ni de la firma de autoridad en el publisher,
pero esa excepcion solo acepta el envelope exacto producido por
`UnitreeRealRuntime.trigger_emergency_stop`: campos cerrados, topic y tipo fijos,
`category=safety`, `action=stop`, parametros booleanos canonicos y routing
`StopMove` API 1003 sin campos extra. Desaloja movimiento pendiente, interrumpe
esperas y usa un cliente SDK prioritario con timeout SDK de hasta 0.5 s y deadline
host. Las paradas concurrentes se agrupan por epoch. Si un `Move` ya estaba en
vuelo, se envia una parada inmediata y otra despues de cerrar ese despacho antes
de completar el epoch; un timeout o fallo mantiene bloqueado todo `Move` posterior.
No es un E-stop fisico certificado hasta completar la validacion de campo.

Los barridos se ejecutan en un worker como secuencias finitas
`Move -> StopMove`, con parada entre segmentos y al final. El callback ROS nunca
duerme y la cola pendiente es acotada. Cada `Move` SDK2 exige un estado vivo del
mismo `TFG_TARGET_MODE`, sin bloqueos y recibido hace menos de un segundo. Un
envelope directo no puede saltarse esa puerta.

En SDK2, los pares `(command_id, authority.nonce)` aceptados se guardan como hashes
con dominio separado en `var/go2_command_bridge/replay_state.json` (ruta
configurable con `TFG_GO2_BRIDGE_REPLAY_STATE_PATH`). El archivo privado se
actualiza de forma atomica y sobrevive reinicios. Estado ausente en una instalacion
nueva se crea; estado corrupto, ruta insegura o fallo de persistencia bloquea
comandos no stop. Nunca se persisten el envelope, el nonce ni material de clave en
claro.

La calibracion fisica y el primer contacto con el robot permanecen como el
siguiente objetivo de laboratorio. Hasta completar ambos con operador presente y
parada de emergencia fisica accesible, el bridge se mantiene en observacion o
`dry_run`; una plantilla, un preflight o evidencia offline no habilitan movimiento.

Los estados `dispatched_unconfirmed` y `priority_stop_dispatched` solo confirman
que el SDK acepto el despacho correspondiente, no posicion, inmovilidad fisica ni
resultado final. Eso solo puede afirmarse con telemetria validada durante la
sesion presencial.

## Estado

Contrato/stub testeable. El paquete traduce y valida el envelope del runtime
(`envelope_translator.py`): `EnvelopeTranslator` mapea el JSON de
`/tfg/go2/high_level_command` a un `VendorCommand` (Sport `rt/api/sport/request`
con api_id, o uSLAM `rt/uslam/client_command`), re-validando el topic fijo, la
presencia de `vendor_routing` y bloqueando acrobacias (defensa en profundidad).

NO publica control fisico por defecto. `DryRunBridge` permite probar el flujo
completo sin tocar el robot. El SDK local sigue siendo una dependencia opcional:
los tests usan un cliente falso y no requieren ROS, red ni robot.

### Alternativa WebRTC (`webrtc_publisher.py`)

`WebRtcBridgePublisher` implementa TODO el contrato salvo la conexion fisica:
- `build_request(vendor_command)` (puro, testeado) construye el request del vendor:
  Sport -> `rt/api/sport/request` con `header.identity.{id, api_id}` y `parameter`
  (JSON); uSLAM -> `rt/uslam/client_command` con el string. Re-valida (acrobacias,
  api_id) como defensa en profundidad.
- `publish(vendor_command)` es fail-closed: envia solo si re-valida, esta `armed`
  (salvo la parada, que nunca depende del armado) y hay una `connection` cableada.

La conexion WebRTC sigue disponible como alternativa experimental, no como
requisito del camino principal SDK2. Requiere una `BridgeConnection` externa que
abra el DataChannel y gestione sus credenciales fuera de Git. El `api_id` y el
framing exacto se mantienen marcados para verificacion presencial. Validado
offline en `tests/test_go2_bridge_webrtc_publisher.py`.
