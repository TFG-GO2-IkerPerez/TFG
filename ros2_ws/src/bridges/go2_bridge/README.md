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
lanza a proposito. El dia de laboratorio solo hay que implementar un
`AbstractBridgePublisher` concreto cuyo `publish()` abra el DataChannel WebRTC/AES
y envie el `VendorCommand` (credenciales fuera de git). `DryRunBridge` permite
probar el flujo completo sin tocar el robot. Validado offline en
`tests/test_go2_bridge_translator.py`.
