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
7. `go2_bridge`
   Consume envelopes auditados de `/tfg/go2/high_level_command`. Su backend
   por defecto es `dry_run`; el backend SDK2, cuando se arma, solo acepta
   `StopMove` y `Move` acotado.
8. `d1_bridge`
   Sigue siendo una frontera futura: no hay bridge D1 fisico validado.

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

La simulacion y el robot real no comparten permiso de movimiento. En
`SIMULATION`, Nav2 solo entrega velocidad por
`/cmd_vel -> nav2_collision_monitor -> /cmd_vel_safe`. En perfiles
`HARDWARE_*`, el movimiento depende de los gates de estado en vivo, del
`SafetySupervisor`, del perfil, del bridge y de evidencia presencial; el
estado inicial `HARDWARE_SAFE_LAB` solo permite observabilidad y parada.

## Contrato HRI actual

El contrato de acciones se puede consultar en:

```text
/api/action-contract
```

Este contrato es la frontera estable entre lenguaje natural y robotica. El
`SemanticInterpreter` puede aportar un candidato JSON validado, incluso desde
la activacion protegida del modelo local v8, pero no publica ROS ni llama a
`TaskManager`; el candidato vuelve a pasar por parser, grafo y seguridad. En
simulacion lo ejecuta `mock_hw`; en la ruta real se mapea a adaptadores:

- Nav2 para `go_to_pose` y `return_home`;
- ArUco para `approach_marker` e `inspect_marker`;
- MoveIt/D1 para inspeccion o agarre basico;
- camaras ROS o bridge host para `take_snapshot`.

La unica ruta Go2 implementada hacia canal vendor es
`UnitreeRealRuntime -> /tfg/go2/high_level_command -> go2_bridge`. Su apertura
SDK2 exige `TFG_GO2_BRIDGE_ARMED=1`, un perfil
`HARDWARE_MICRO_LAB`, `HARDWARE_MAPPED_LAB` o `HARDWARE_FULL_LAB`, interfaz y
dominio SDK2 explicitos, y `TFG_GO2_GATE_REPORT_PATH` fresco y valido. Nada de
ello acredita aun que el Go2 fisico haya parado o se haya movido con seguridad.
