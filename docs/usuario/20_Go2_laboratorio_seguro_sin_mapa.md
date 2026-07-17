# Go2 laboratorio seguro sin mapa

Estado: preparacion para laboratorio real revisada el **2026-06-14**.

> **Decision vigente (2026-07-17).** D1 es solo simulacion y no se conecta ni
> publica hacia hardware Go2. Las acciones de brazo se demuestran en Gazebo.
> La camara orbital externa es primaria cuando existe y la camara Go2 es
> auxiliar. Un giro de 360 grados no es un paso por defecto: solo fallback
> acotado y justificado por cobertura LiDAR o percepcion. `SafetySupervisor` y
> `action_state` conservan la verdad de autorizacion, progreso y resultado.

## Objetivo

Usar el mismo flujo de voz y observabilidad preparado en simulacion, pero contra el Go2 real de forma conservadora, sin mapa del laboratorio y sin integrar D1. La percepcion primaria de objetos usa una camara orbital externa fija, por defecto Intel RealSense D455; cualquier objetivo navegable sigue bloqueado hasta completar localizacion 3D, TF y validacion presencial.

La regla de seguridad es estricta: sin mapa real, sin `map -> odom -> base_link` estable y sin adaptador Unitree validado, la interfaz de voz no debe mover el robot. Primero se valida red, camara, lidar, odometria, TF, rosbag y contrato HRI en modo bloqueado.

Esto no significa que el TFG renuncie al movimiento real. Significa que la ruta real queda separada de la demo grande de Gazebo:

| Perfil | Uso | Estado |
|---|---|---|
| `SIMULATION` | mundo grande Gazebo/Nav2, patrullas, objetivos, ArUco/D1 mock | ejecutable |
| `HARDWARE_SAFE_LAB` | Go2 real sin mapa: voz, estado, camara, rosbag, parada auditada | ejecutable por defecto |
| `HARDWARE_MICRO_LAB` | 20 cm, giros de 15 grados, pruebas basicas en zona marcada de unos 3 x 3 m, empezando por subzona central | implementado y gated; requiere validacion presencial |
| `HARDWARE_MAPPED_LAB` | navegacion real sobre mapa pequeno del laboratorio | bloqueado hasta validar fisicamente mapa, localizacion, TF, geofence, parada y adaptador Nav2/uSLAM |
| `HARDWARE_ARM_LAB` | no habilita D1 | decision superada: D1 solo en Gazebo |

El endpoint que refleja esto en la interfaz es:

```bash
curl http://127.0.0.1:8000/api/lab-plan
```

## Que puede ver el robot ahora

Depende de los topicos que exporte el Go2 en esa sesion. La ruta preparada en este repo permite comprobar:

| Fuente | Uso inmediato | Estado TFG |
|---|---|---|
| Camara externa fija D455 | entrada primaria YOLO26 y captura read-only por `/tfg/orbital/color/image_raw` | sin extrinsecos solo inventario 2D; movimiento exige calibracion privada valida, fresca y hasheada |
| Camara frontal Go2 | imagen de diagnostico opcional en RViz mediante relay a `/go2/front_camera/image_raw` | no alimenta vision primaria |
| Lidar/utlidar | autoridad local de obstaculos/seguridad, observabilidad y nubes | nunca se asocia a bbox de la camara externa |
| Odometria/estado | confirmar movimiento y grabar bags | lectura |
| TF reales | comprobar frames disponibles antes de RViz/Nav2 | lectura |
| ArUco | marcador visual para calibracion y zonas fijas, complementario a YOLO26 | preparado si hay imagen ROS y calibracion suficiente |
| Brazo D1 | mock visible solo en Gazebo | sin conexion ni publicacion en Go2 |

Sin vision avanzada de otro TFG, la estrategia razonable es usar marcadores visuales simples y destinos conocidos manualmente:

- ArUco grande pegado en una zona o soporte estable.
- Carteles fisicos con texto para humanos, pero el robot solo tratara el ID ArUco o el topico de imagen.
- Zonas semanticas nombradas manualmente: `zona segura`, `punto 32`, `estacion de inspeccion`.
- Nada de "busca cualquier objeto peligroso" hasta tener detector real.

## Modo seguro de voz para Go2

Script:

```bash
cd ~/TFG/TFG
./scripts/go2_lab_day.sh session --backend whisper --interface "$TFG_GO2_INTERFACE" --no-open-ufw
```

La sesion anterior mantiene el preflight activado; `--no-open-ufw` solo evita
modificar UFW. No uses `--no-preflight` en este flujo.

Iconos V2 instalados por el launcher canonico:

```text
V2 18 Go2 Lab Voz Segura
V2 19 Go2 Assets laboratorio
V2 20 Go2 Lab STOP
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

Antes de abrir la sesion, el operador configura los topics de la camara primaria
con `TFG_PRIMARY_CAMERA_IMAGE_TOPIC`, `TFG_PRIMARY_CAMERA_DEPTH_TOPIC`,
`TFG_PRIMARY_CAMERA_INFO_TOPIC` y `TFG_PRIMARY_CAMERA_FRAME_ID`. Tambien aporta
un artefacto privado de calibracion mediante `TFG_PRIMARY_CAMERA_CALIBRATION_*`.
Sin metadatos de calibracion, el lanzador permite exclusivamente inventario 2D
read-only, sin coordenadas ni goals. Si se declara una calibracion parcial,
invalida, caducada o con SHA-256 distinto, aborta. El relay Go2 requiere
`TFG_GO2_FRONT_VIDEO_RELAY_ENABLE=1` y sigue siendo solo diagnostico.

Para parar:

```bash
./scripts/stop_go2_lab_safe_voice.sh
```

Usa `V2 20 Go2 Lab STOP` para cerrar ese modo.

## Secuencia de laboratorio recomendada

### 1. Actualizar y reinstalar iconos

```bash
cd ~/TFG/TFG
./scripts/update_host_repos.sh
./scripts/install_v2_visualizacion_desktop.sh
```

El instalador heredado `install_ubuntu_desktop_launchers.sh` queda disponible
solo para accesos ROS individuales. La interfaz principal y el flujo Go2 usan V2.

Puedes reinstalar los iconos V2 con:

```bash
./scripts/install_v2_visualizacion_desktop.sh
```

Icono nuevo para la auditoria estatica:

```text
V2 21 Go2 Static Readiness
```

### 2. Conectar Ethernet

El Go2 usa IPs fijas. No uses las IPs del robot en tu PC.

Valores conocidos:

```text
Go2: 192.168.123.18
Go2: 192.168.123.161
PC Ubuntu recomendado: 192.168.123.51/24
Interfaz del host: se detecta con `ip -br link` y se guarda como `TFG_GO2_INTERFACE`
```

Preflight:

```bash
TFG_SUDO_PASSWORD='<password sudo>' ./scripts/preflight_go2_ethernet.sh --interface "$TFG_GO2_INTERFACE" --configure --open-ufw
```

### 3. Auditoria estatica sin mover

Antes de abrir la voz contra hardware, ejecuta el doctor de solo lectura:

```bash
./scripts/go2_lab_static_readiness.sh --interface "$TFG_GO2_INTERFACE" --require-pass
```

Este script:

- prepara o verifica Ethernet/DDS;
- fuerza CycloneDDS;
- comprueba que `ROS_LOCALHOST_ONLY` no bloquee la red;
- lista topics/nodos;
- revisa camara, TF, odometria, lidar, estado y canales candidatos;
- ejecuta `probe_go2_observability.sh`;
- deja logs en `var/go2_lab_safe/static_readiness_YYYYMMDD-HHMMSS/`;
- no publica movimiento, brazo ni comandos Unitree.

Si un topic no aparece, se documenta como capacidad no exportada en esa sesion. No se debe compensar publicando manualmente en canales de control.

### 4. Abrir observabilidad sin mover

```bash
./scripts/probe_go2_observability.sh --interface $TFG_GO2_INTERFACE --timeout 4
./scripts/go2_rviz_observability.sh --interface $TFG_GO2_INTERFACE
```

Validacion minima:

- ping a `192.168.123.18` o `192.168.123.161`;
- `ROS_LOCALHOST_ONLY` desactivado;
- `RMW_IMPLEMENTATION=rmw_cyclonedds_cpp`;
- `CYCLONEDDS_URI` apuntando a `~/.config/tfg/cyclonedds-lab.xml`;
- imagen de camara en RViz o snapshot guardado;
- si hay `/tf`, `/odom`, `/utlidar/*`, grabarlos con rosbag.

### 5. Arrancar voz segura

```bash
./scripts/run_go2_lab_safe_voice.sh --backend whisper --interface $TFG_GO2_INTERFACE
```

Frases seguras para probar:

```text
robot, estado
robot, saca una foto
robot para
robot, aborta emergencia a zona segura
robot, avanza 20 centimetros
robot, gira izquierda 15 grados
robot, avanza medio metro
robot, ve al punto 32
robot, busca el punto amarillo
robot, prepara brazo
```

Las ordenes de micro-movimiento (`20 centimetros`, `15 grados`) tambien deben quedar bloqueadas en `HARDWARE_SAFE_LAB`. La diferencia es que el panel indicara que son comandos reconocidos para una fase posterior, no comandos desconocidos. Eso permite mostrar a los revision tecnica que la bateria real esta preparada pero no se ejecuta sin parada/adaptador/zona validada.

La frontera tecnica completa entre mocks, contratos de voz y robot real esta en:

```text
docs/usuario/21_Contratos_mocks_y_robot_real.md
```

## Zona fisica inicial para laboratorio

Prepara una zona visible y sencilla, no un circuito complejo. El plan reserva un geofence manual de unos 3 x 3 m y empieza con una subzona central para los primeros movimientos.

```text
Tamano inicial recomendado: 3.0 m x 3.0 m
Subzona activa inicial: 1.2 m x 1.2 m alrededor del robot
Inicio: robot centrado y parado
Movimiento permitido inicialmente: ninguno
Movimiento futuro: avance <= 0.20 m, retroceso <= 0.10 m, giro <= 15 grados
Navegacion Nav2: no usar hasta mapa real
Brazo D1: solo demostracion en Gazebo; bloqueado en Go2
```

Si el laboratorio real ofrece mas espacio, no se improvisa: se mide el perimetro, se guarda el mapa, se actualiza `config/lab/go2_lab_micro_area.yaml` y solo entonces se pasa de micro-movimiento a `HARDWARE_MAPPED_LAB`. Ese perfil permanece bloqueado hasta validar presencialmente el mapa, la localizacion, `map -> odom -> base_link`, el geofence, la parada fisica/vendor y el adaptador de navegacion. La simulacion grande no se copia ciegamente al robot real; sirve como gemelo de comportamiento y contrato, mientras el mapa fisico se adapta a lo que midan SLAM/odom/TF en la sala.

Secuencia fisica recomendada:

1. Colocar el robot quieto en la zona marcada.
2. Ejecutar `preflight_go2_ethernet.sh`.
3. Abrir `V2 18 Go2 Lab Voz Segura`.
4. Comprobar camara/RViz/rosbag.
5. Probar voz de solo lectura.
6. Probar que `avanza 20 centimetros` se reconoce y se bloquea.
7. Solo despues de revisar parada real con el supervisor, plantear activar micro-movimiento dentro de la subzona central.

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
| `robot, prepara brazo` | D1 mock visible en Gazebo/RViz | bloqueado en Go2 |
| `robot para` | `Twist` cero en simulacion | permitido como flujo logico; parada hardware real pendiente de contrato |
| `robot, estado` | snapshot runtime | permitido |

## Etiquetas fisicas recomendadas

Para una primera sesion antes de habilitar objetivos navegables de YOLO26:

1. Genera e imprime 3 ArUco grandes: `23`, `32`, `40`.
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

Generacion desde Ubuntu:

```bash
cd ~/TFG/TFG
./scripts/prepare_go2_lab_safe_assets.sh --open
```

Salida esperada:

```text
var/lab_markers/aruco_23_tfg-23_inspeccion.png
var/lab_markers/aruco_32_tfg-32_checkpoint.png
var/lab_markers/aruco_40_tfg-40_riesgo.png
var/go2_lab_safe/lab_checklist_latest.md
```

La especificacion versionada del area fisica inicial esta en:

```text
config/lab/go2_lab_micro_area.yaml
```

Colocacion:

- usa papel mate o cartulina;
- coloca el marcador vertical, estable y bien iluminado;
- no lo pegues en el suelo;
- deja al menos 40-60 cm de distancia libre delante;
- no pidas aproximacion autonoma hasta tener pose visual en `map`.

## Cuando se podra mover el Go2 desde voz

El primer `Move` real debe ejecutarse exclusivamente mediante el procedimiento y
la interfaz del vendor, con el supervisor presente, y queda bloqueado hasta
conservar evidencia de que `Move` y `StopMove` corresponden al firmware real.
No se habilita por tener un contrato, una plantilla o una prueba offline.

Solo cuando se cumplan todos estos puntos:

1. Hay canal de parada real validado con el supervisor.
2. El adaptador `UnitreeRealRuntime` publica comandos correctos al Go2.
3. La orden `robot para` se prueba primero con el robot elevado o asegurado.
4. Hay limites de velocidad conservadores.
5. Hay una zona fisica despejada.
6. Para Nav2, existe mapa real, localizacion estable y TF estable; esto es un
   prerrequisito fisico bloqueante para `HARDWARE_MAPPED_LAB`.
7. Para ArUco, existe transformacion de camara al frame del robot/mapa.
8. D1 no forma parte de la sesion Go2: su evidencia se limita a Gazebo.

Hasta entonces, el modo `HARDWARE` debe permanecer bloqueado para movimiento y
`HARDWARE_MAPPED_LAB` debe permanecer bloqueado aunque su contrato este
implementado.

## Evidencia a guardar en la primera sesion

```bash
source ./scripts/source_unitree_go2_env.sh
ros2 topic list | tee var/go2_ethernet_logs/topics-confirmed.txt
ros2 node list | tee var/go2_ethernet_logs/nodes-confirmed.txt
./scripts/go2_lab_day.sh record-readonly
```

El grabador selecciona automaticamente solo los topicos visibles declarados en
`config/lab/go2_real_adapter_contract.json`. Nunca incluye candidatos de
control como `/arm_Command` o `/api/sport/request`. Deten la captura con
`Ctrl+C` y deja tambien el log de `probe_go2_observability.sh`.
## Gates obligatorios antes de la sesion

Inicia una sesion presencial, registra los cinco gates de
`HARDWARE_SAFE_LAB` y genera el informe:

```bash
cd ~/TFG/TFG
export TFG_GO2_GATE_SESSION="go2-lab-YYYYMMDD"
export TFG_GO2_GATE_OPERATOR="$USER"
./scripts/go2_lab_day.sh gates-init
# Registra cada gate con go2_lab_gate_evidence.sh record.
./scripts/go2_lab_day.sh gates-report
export TFG_GO2_GATE_REPORT_PATH="$PWD/var/go2_lab_safe/gate_evidence/$TFG_GO2_GATE_SESSION/report_latest.json"
./scripts/go2_lab_day.sh session --interface $TFG_GO2_INTERFACE
```

`go2_lab_day.sh session` encadena:

1. muestra requisitos y exige escribir `SOLO LECTURA`;
2. `validate_hri_offline_release.sh`;
3. preflight Ethernet/CycloneDDS;
4. auditoria real de solo lectura;
5. validacion estructural del gate report;
6. probe obligatorio con muestras de telemetria de estado;
7. panel de voz `HARDWARE_SAFE_LAB`.

El wrapper directo `run_go2_lab_safe_voice.sh` tambien ejecuta el gate por
defecto. La opcion `--skip-offline-release` existe solo para wrappers que ya lo
hayan completado en esa misma secuencia. En ejecucion no interactiva se exige
`--confirm-readonly`; los iconos Desktop no lo pasan y conservan la
confirmacion humana.

## Evidencia presencial append-only

El registro presencial se crea con:

```bash
export TFG_GO2_GATE_SESSION="go2-lab-YYYYMMDD"
export TFG_GO2_GATE_OPERATOR="$USER"
./scripts/go2_lab_day.sh gates-init
```

Registra cada comprobacion con `scripts/go2_lab_gate_evidence.sh record` y
consulta el resumen con:

```bash
./scripts/go2_lab_day.sh gates-report
```

Este flujo no modifica `publish_control=false`, no publica ROS y no activa
movimiento. La guia completa esta en
`docs/usuario/29_Evidencia_gates_Go2.md`.

Antes de probar movimiento prepara tambien el checklist de parada:

```bash
./scripts/go2_lab_day.sh stop-protocol
```

El script `go2_lab_day.sh stop` detiene procesos del host. No sustituye la
parada fisica/vendor del Go2. Consulta
`docs/usuario/30_Protocolo_parada_fisica_Go2.md`.

Para una vista global antes de empezar:

```bash
./scripts/go2_lab_day.sh review
```

Ese informe confirma si la sesion esta lista para lectura real y mantiene
`physical_motion_allowed=false` mientras no exista adaptador validado.
