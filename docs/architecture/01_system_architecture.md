# Arquitectura del sistema

## Objetivo

Separar claramente:

- entorno reproducible
- procesamiento de voz
- contratos ROS 2
- bridges de hardware
- ruta de simulacion frente a ruta de robot real

## Bloques principales

1. `voice_gateway`
   Expone la UI web y la API HTTP para texto/audio.
2. `intent_parser`
   Convierte lenguaje natural en un comando de alto nivel.
3. `safety_supervisor`
   Decide si el comando se bloquea, se confirma o se ejecuta.
4. `task_manager`
   Orquesta la ejecucion mock y la ruta ROS 2.
5. `go2_d1_interfaces`
   Fija mensajes y servicios compartidos.
6. `mock_hw`
   Simula actuadores y estados para desarrollo desacoplado.
7. `go2_bridge` y `d1_bridge`
   Adaptadores futuros hacia hardware real.

## Despliegue soportado

### Desarrollo y simulacion

- host Windows
- Docker Desktop
- backend Linux interno de Docker Desktop
- perfiles `dev`, `voice`, `sim`, `asr-whisper`, `asr-vosk`
- perfil `asr-openai` opcional para transcripcion cloud con clave externa
- la imagen `release` omite `go2_video_bridge` por defecto porque ese puente requiere dependencias `unitree_go`; se compila con `scripts/build_go2_video_bridge.sh` en el host que tenga el workspace Unitree preparado

### Hardware real

- host Ubuntu 22.04 nativo
- Docker Engine
- perfil `hw`
- `network_mode: host`
- `rmw_cyclonedds_cpp`

## Layout del workspace

```text
ros2_ws/src/interfaces/
ros2_ws/src/mocks/
ros2_ws/src/core/
ros2_ws/src/apps/
ros2_ws/src/bridges/
ros2_ws/src/bringup/
```

## Regla operativa

No se integra hardware real sin que exista antes:

- contrato ROS 2 fijado
- mock equivalente
- smoke mock estable
- build Docker reproducible

## Contrato HRI actual

El contrato de acciones se puede consultar en:

```text
/api/action-contract
```

Este contrato es la frontera estable entre lenguaje natural y robotica. En simulacion lo ejecuta `mock_hw`; en la ruta real se mapeara a adaptadores:

- Nav2 para `go_to_pose` y `return_home`;
- ArUco para `approach_marker` e `inspect_marker`;
- MoveIt/D1 para inspeccion o agarre basico;
- camaras ROS o bridge host para `take_snapshot`.
