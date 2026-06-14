# go2_bridge

## Propósito

Encapsular `unitree_sdk2` y exponer acciones seguras del Go2W.

## Dependencias

- `unitree_sdk2`
- `unitree_ros2` o wrapper equivalente validado

## Entradas y salidas

- entrada: comandos de locomoción de alto nivel
- salida: órdenes concretas al Go2W y estado del robot

## Estado

Contrato/stub testeable. El paquete YA traduce y valida el envelope del runtime
(`envelope_translator.py`): `EnvelopeTranslator` mapea el JSON de
`/tfg/go2/high_level_command` a un `VendorCommand` (Sport `rt/api/sport/request`
con api_id, o uSLAM `rt/uslam/client_command`), re-validando el topic fijo, la
presencia de `vendor_routing` y bloqueando acrobacias (defensa en profundidad).

NO publica control fisico por defecto: `UnimplementedBridgePublisher.publish()`
lanza a proposito. `DryRunBridge` permite probar el flujo completo sin tocar el
robot. Validado offline en `tests/test_go2_bridge_translator.py`.

### Esqueleto del publisher real (`webrtc_publisher.py`)

`WebRtcBridgePublisher` implementa TODO el contrato salvo la conexion fisica:
- `build_request(vendor_command)` (puro, testeado) construye el request del vendor:
  Sport -> `rt/api/sport/request` con `header.identity.{id, api_id}` y `parameter`
  (JSON); uSLAM -> `rt/uslam/client_command` con el string. Re-valida (acrobacias,
  api_id) como defensa en profundidad.
- `publish(vendor_command)` es fail-closed: envia solo si re-valida, esta `armed`
  (salvo la parada, que nunca depende del armado) y hay una `connection` cableada.

**El unico punto a rellenar el dia de laboratorio** es una `BridgeConnection` (un
objeto con `.send(request)`) que abra el DataChannel WebRTC, cifre AES y enmarque
el mensaje segun el firmware. Sin credenciales en git: `robot_ip` viene de
`TFG_GO2_ROBOT_IP` y la AES la gestiona la `connection`. El `api_id` y el framing
exacto deben verificarse contra el robot (`verify_on_robot: true`). Validado offline
en `tests/test_go2_bridge_webrtc_publisher.py`.
