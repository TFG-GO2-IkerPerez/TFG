# Go2 laboratorio seguro sin mapa

Estado: preparacion para laboratorio real del **2026-05-27**.

## Objetivo

Usar el mismo flujo de voz y observabilidad preparado en simulacion, pero contra el Go2 real de forma conservadora, sin mapa del laboratorio y sin depender todavia de YOLO, brazo D1 real ni MoveIt/D1 homologado.

La regla de seguridad es estricta: sin mapa real, sin `map -> odom -> base_link` estable y sin adaptador Unitree validado, la interfaz de voz no debe mover el robot. Primero se valida red, camara, lidar, odometria, TF, rosbag y contrato HRI en modo bloqueado.

## Que puede ver el robot ahora

Depende de los topicos que exporte el Go2 en esa sesion. La ruta preparada en este repo permite comprobar:

| Fuente | Uso inmediato | Estado TFG |
|---|---|---|
| Camara frontal Go2 | ver imagen en RViz mediante bridge host-only a `/go2/front_camera/image_raw` | preparado |
| Camara externa/RealSense si publica ROS | verla en RViz/rqt si existe `/image_raw` o topico equivalente | preparado como entrada |
| Lidar/utlidar | observabilidad, nubes, mapas del propio Go2 si se publican | lectura, no control |
| Odometria/estado | confirmar movimiento y grabar bags | lectura |
| TF reales | comprobar frames disponibles antes de RViz/Nav2 | lectura |
| ArUco | marcador visual simple para identificar zonas sin YOLO | preparado si hay imagen ROS y calibracion suficiente |
| Brazo D1 | comandos mock/contrato de alto nivel, no movimiento real | bloqueado |

Sin vision avanzada de otro TFG, la estrategia razonable es usar marcadores visuales simples y destinos conocidos manualmente:

- ArUco grande pegado en una zona o soporte estable.
- Carteles fisicos con texto para humanos, pero el robot solo tratara el ID ArUco o el topico de imagen.
- Zonas semanticas nombradas manualmente: `zona segura`, `punto 32`, `estacion de inspeccion`.
- Nada de "busca cualquier objeto peligroso" hasta tener detector real.

## Modo seguro de voz para Go2

Script:

```bash
cd ~/TFG/TFG
./scripts/run_go2_lab_safe_voice.sh --backend whisper --interface enp2s0
```

Icono de escritorio:

```text
TFG Go2 Lab Voz Segura
```

Este modo arranca:

- preflight Ethernet/DDS con CycloneDDS;
- probe de observabilidad del Go2;
- panel web en `http://127.0.0.1:8000/demo`;
- backend de voz `whisper` local, salvo que se indique otro;
- RViz Go2 observabilidad si hay escritorio grafico;
- `TFG_TARGET_MODE=HARDWARE`;
- `TFG_GO2_REAL_MOTION_ENABLE=0`;
- `VOICE_GATEWAY_USE_ROS_ORCHESTRATOR=0`.

Consecuencia: el panel reconoce voz y traduce intenciones, pero bloquea movimiento, brazo y navegacion real. Esto es intencionado para proteger el robot compartido.

Para parar:

```bash
./scripts/stop_go2_lab_safe_voice.sh
```

Icono:

```text
TFG Go2 Lab STOP
```

## Secuencia de laboratorio recomendada

### 1. Actualizar y reinstalar iconos

```bash
cd ~/TFG/TFG
./scripts/update_host_repos.sh
./scripts/install_ubuntu_desktop_launchers.sh
```

### 2. Conectar Ethernet

El Go2 usa IPs fijas. No uses las IPs del robot en tu PC.

Valores conocidos:

```text
Go2: 192.168.123.18
Go2: 192.168.123.161
PC Ubuntu recomendado: 192.168.123.51/24
Interfaz habitual: enp2s0
```

Preflight:

```bash
TFG_SUDO_PASSWORD=0000 ./scripts/preflight_go2_ethernet.sh --interface enp2s0 --open-ufw
```

### 3. Abrir observabilidad sin mover

```bash
./scripts/probe_go2_observability.sh --interface enp2s0 --timeout 4
./scripts/go2_rviz_observability.sh --interface enp2s0
```

Validacion minima:

- ping a `192.168.123.18` o `192.168.123.161`;
- `ROS_LOCALHOST_ONLY` desactivado;
- `RMW_IMPLEMENTATION=rmw_cyclonedds_cpp`;
- `CYCLONEDDS_URI` apuntando a `~/.config/tfg/cyclonedds-lab.xml`;
- imagen de camara en RViz o snapshot guardado;
- si hay `/tf`, `/odom`, `/utlidar/*`, grabarlos con rosbag.

### 4. Arrancar voz segura

```bash
./scripts/run_go2_lab_safe_voice.sh --backend whisper --interface enp2s0
```

Frases seguras para probar:

```text
robot, estado
robot, saca una foto
robot para
robot, aborta emergencia a zona segura
robot, avanza medio metro
robot, ve al punto 32
robot, busca el punto amarillo
robot, prepara brazo
```

Las cuatro ultimas deben quedar bloqueadas en hardware seguro. Eso demuestra que el contrato HRI entiende la orden, pero no toca el robot mientras no exista mapa/adaptador homologado.

## Comandos: simulacion frente a robot real

| Voz | Simulacion Gazebo/Nav2 | Go2 real sin mapa |
|---|---|---|
| `robot, avanza medio metro` | ejecuta `/cmd_vel` acotado por odometria | bloqueado |
| `robot, gira izquierda 45 grados` | ejecuta giro acotado | bloqueado |
| `robot, ve al punto 32` | Nav2 a destino conocido del mapa semantico | bloqueado hasta mapa real |
| `robot, patrulla las zonas peligrosas` | secuencia Nav2 con dwell-time | bloqueado hasta mapa real |
| `robot, explora el laboratorio` | ruta semantica mock; nodo frontier opcional no estable por defecto | bloqueado hasta SLAM/TF estable |
| `robot, busca el punto amarillo` | vision mock -> Nav2 | bloqueado hasta detector real o ArUco validado |
| `robot, acercate al marcador aruco 23` | ArUco mock -> Nav2 | bloqueado hasta pose ArUco real y geofence |
| `robot, saca una foto` | camara mock `sensor_msgs/Image` | permitido como lectura/camara |
| `robot, prepara brazo` | D1 mock visible en RViz | bloqueado hasta D1/MoveIt real |
| `robot para` | `Twist` cero en simulacion | permitido como flujo logico; parada hardware real pendiente de contrato |
| `robot, estado` | snapshot runtime | permitido |

## Etiquetas fisicas recomendadas

Para una primera sesion sin YOLO:

1. Imprime 3 ArUco grandes: `23`, `32`, `40`.
2. Coloca cada marcador en una pared o soporte vertical, no en el suelo.
3. Mide a mano una zona segura del laboratorio y marcala con cinta.
4. No intentes que el robot vaya a un marcador hasta que exista pose `map` fiable.
5. Usa ArUco primero para demostrar deteccion/estado, no aproximacion autonoma.

Asignacion sugerida:

| ID | Significado HRI | Uso inicial |
|---|---|---|
| 23 | Estacion de inspeccion critica | deteccion y snapshot |
| 32 | Checkpoint conocido | etiqueta manual de zona |
| 40 | Zona de vertido/material peligroso | deteccion y reporte |

## Cuando se podra mover el Go2 desde voz

Solo cuando se cumplan todos estos puntos:

1. Hay canal de parada real validado con el profesor.
2. El adaptador `UnitreeRealRuntime` publica comandos correctos al Go2.
3. La orden `robot para` se prueba primero con el robot elevado o asegurado.
4. Hay limites de velocidad conservadores.
5. Hay una zona fisica despejada.
6. Para Nav2, existe mapa real y TF estable.
7. Para ArUco, existe transformacion de camara al frame del robot/mapa.
8. Para brazo D1, existe interfaz MoveIt/D1 entregada y probada por el otro TFG.

Hasta entonces, el modo `HARDWARE` debe permanecer bloqueado para movimiento.

## Evidencia a guardar manana

```bash
source ./scripts/source_unitree_go2_env.sh
ros2 topic list | tee var/go2_ethernet_logs/topics-confirmed.txt
ros2 node list | tee var/go2_ethernet_logs/nodes-confirmed.txt
./scripts/rosbag_record.sh --label go2-observability /tf /tf_static /odom /sportmodestate /lf/sportmodestate /go2/front_camera/image_raw
```

Si alguno de esos topicos no existe, no pasa nada: graba solo los que existan y deja el log de `probe_go2_observability.sh`.
