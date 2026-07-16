# Go2 por Ethernet y descubrimiento desde Ubuntu

## Objetivo

Conectar el Unitree Go2 por cable Ethernet al PC Ubuntu y comprobar que el host descubre el robot por red/DDS antes de ejecutar control real.

Este procedimiento no mueve el robot. Solo prepara red, CycloneDDS y hace comprobaciones de descubrimiento.

## 0. Condiciones previas

- Ubuntu 22.04 nativo preparado con el stack del proyecto.
- Cable Ethernet directo entre PC y Go2, o ambos conectados al mismo switch.
- Robot encendido y en modo seguro.
- GUI no necesaria; se puede hacer por SSH.

Comprueba primero que el stack base esta bien:

```bash
cd ~/TFG/TFG
./scripts/tfg_ubuntu_workstation.sh validate
```

Puede quedar `WARN` en NVIDIA o Tailscale. Eso no bloquea Ethernet Go2.

## Receta exacta de laboratorio desde cero

Usa esta secuencia cuando estes desconectado del cable del Go2 y quieras llegar hasta ver camara.

### A. Conectarte primero al Ubuntu por WiFi

Desde tu PC:

```bash
ssh tfgold@10.175.73.172
```

En la Ubuntu:

```bash
cd ~/TFG/TFG
./scripts/update_host_repos.sh
./scripts/install_ubuntu_desktop_launchers.sh
```

### B. Conectar el cable Ethernet al Go2

Conecta el Ethernet entre el PC Ubuntu y el Go2. No hace falta DHCP.

Lista las interfaces cableadas y selecciona la que exista en este host:

```bash
ip -brief link | grep -E '^(en|eth)'
export TFG_GO2_INTERFACE="<interfaz-cableada-del-host>"
ip -brief addr show "$TFG_GO2_INTERFACE"
```

Usa siempre el nombre que exista en el host. El preflight guarda esa eleccion
como `TFG_GO2_INTERFACE` en `~/.config/tfg/ros_lab.env`; el Centro de Control y
los entrypoints Go2 la reutilizan en los siguientes arranques. No reutilices el
nombre de interfaz de otro portatil.

### C. Preparar IP, DDS y descubrimiento

Comando recomendado para este laboratorio:

```bash
cd ~/TFG/TFG
TFG_SUDO_PASSWORD='<password sudo>' ./scripts/preflight_go2_ethernet.sh --interface "$TFG_GO2_INTERFACE"
```

Aceptacion minima:

- `$TFG_GO2_INTERFACE` tiene enlace fisico activo
- ping a `192.168.123.18` o `192.168.123.161` en `PASS`
- `doctor_ros_lab_network` en `PASS`
- `Workspace Unitree ROS2 cargado` en `PASS`

Si aparece `no muestra carrier activo`, no sigas con ROS: revisa cable, puerto, robot encendido o interfaz incorrecta.

### D. Abrir entorno Go2

```bash
source ./scripts/source_unitree_go2_env.sh
echo "$RMW_IMPLEMENTATION"
echo "$CYCLONEDDS_URI"
echo "${ROS_LOCALHOST_ONLY:-<unset>}"
```

Debe salir:

```text
rmw_cyclonedds_cpp
file:///home/tfgold/.config/tfg/cyclonedds-lab.xml
<unset>
```

### D.1. Comprobar observabilidad real antes de abrir RViz o rqt

```bash
./scripts/probe_go2_observability.sh --interface "$TFG_GO2_INTERFACE" --timeout 4
```

La sonda deja dos JSON en `var/go2_camera/`:

- uno para ROS graph por CycloneDDS (`/tf`, `/tf_static`, `odom`, `imu`)
- otro para DDS/SDK directo (`sportmodestate`, `lowstate`, video)

Si ambos salen sin mensajes, el host esta bien conectado por Ethernet pero el robot no esta exportando aun esos datos al host por los caminos probados. En ese caso RViz no podra ofrecer `map`, `odom` ni sensores reales todavia.

Si el bloque ROS graph si ve mensajes, abre las herramientas del host con:

```bash
./scripts/go2_rviz_observability.sh
./scripts/go2_rqt_observability.sh
```

`go2_rviz_observability.sh` no depende de que `/frontvideostream` sea una imagen
ROS nativa. Levanta un bridge host-only por RPC para publicar
`/go2/front_camera/image_raw` y abre RViz con TF, odom, cloud e imagen. Esta ruta
es solo diagnostica: la percepcion HRI primaria usa la D455 fija en
`/tfg/orbital/*`.

Para una sesion de escritorio centrada solo en camara, usa `go2_front_camera_rviz.sh` o el icono `RViz Bueno Camara`.

### E. Buscar camara publicada por ROS2

```bash
./scripts/find_go2_camera_topics.sh --timeout 15
```

Si encuentra un `sensor_msgs/msg/Image`, abre visor:

```bash
./scripts/go2_camera_view.sh
```

Desde escritorio Ubuntu local tambien puedes usar el icono:

```text
TFG Go2 Camera View
```

Para ArUco sobre ese topico, copia el comando que imprime `find_go2_camera_topics.sh`, o usa este si el topico es `/image_raw`:

```bash
./scripts/smoke_aruco_basic.sh --image-topic /image_raw --camera-info-topic /camera_info --view --timeout 300
```

Icono equivalente para el caso por defecto:

```text
TFG ArUco ROS Topic
```

### F. Si no hay topicos de camara ROS2

Esto no significa que el cable este mal. El Go2 puede exponer la camara frontal mediante su flujo de video y no como `sensor_msgs/msg/Image` visible directamente desde el host.

Primero confirma red:

```bash
ping -c 3 192.168.123.18
ping -c 3 192.168.123.161
```

Despues confirma si hay cualquier topico DDS/ROS:

```bash
timeout -s INT -k 2 15 ros2 topic list
```

Si hay ping pero no hay imagen ROS, prepara la pila host-only de camara:

```bash
cd ~/TFG/TFG
./scripts/bootstrap_go2_camera_host.sh
./scripts/doctor_go2_camera_host.sh
```

Despues abre RViz desde el escritorio Ubuntu local:

```bash
./scripts/go2_front_camera_rviz.sh --interface "$TFG_GO2_INTERFACE"
```

Ese launcher usa por defecto el cliente RPC del SDK en el host, que es la ruta
estable cuando `/frontvideostream` llega fragmentado y no como JPEG directo.
No debe conectarse al pipeline YOLO26 principal: la D455 orbital aporta RGB y
depth alineado; la camara onboard queda como evidencia diagnostica opt-in.

O guarda una captura unica sin GUI:

```bash
./scripts/go2_front_camera_bridge.sh --interface "$TFG_GO2_INTERFACE" --once --snapshot ./var/go2_camera/front-camera-latest.jpg
```

Este camino no instala nada en el robot. Solo prepara el host Ubuntu para leer la camara y publicarla localmente.

## 1. Identificar la interfaz Ethernet

Conecta el cable y ejecuta:

```bash
ip -brief link
ip -brief addr
```

Busca una interfaz cableada tipo:

```text
enp3s0
eno1
eth0
```

Evita usar:

- `lo`
- `docker0`
- `tailscale0`
- `wlp...` si estas probando cable Ethernet directo

## 2. Quitar modo local ROS

Si vienes de simulacion local:

```bash
unset ROS_LOCALHOST_ONLY
```

Si `ROS_LOCALHOST_ONLY=1`, ROS2 solo mira dentro de tu PC y no vera el Go2.

## 3. Elegir IP del PC

La IP exacta depende de la configuracion del Go2/laboratorio.

Valores de este laboratorio:

- subred: `192.168.123.0/24`
- IP del PC Ubuntu: una libre dentro de la subred, por defecto `192.168.123.51/24`
- PCs del Go2: `192.168.123.18` y `192.168.123.161`

No uses en tu PC las IPs `192.168.123.18` ni `192.168.123.161`, porque pertenecen al Go2.
No hace falta montar DHCP si el robot ya usa IPs fijas; basta con poner una IP estatica temporal en la NIC cableada del PC.

Comando manual equivalente:

```bash
sudo ip link set "$TFG_GO2_INTERFACE" up
sudo ip addr add 192.168.123.51/24 dev "$TFG_GO2_INTERFACE"
```

Si ya has puesto otra IP libre, como `192.168.123.32/24`, tambien sirve. Evita siempre `.18` y `.161`.

## 4. Preflight automatico recomendado

Ejemplo con interfaz explicita:

```bash
cd ~/TFG/TFG
./scripts/preflight_go2_ethernet.sh \
  --interface "$TFG_GO2_INTERFACE" \
  --robot-ip 192.168.123.18 \
  --robot-ip 192.168.123.161
```

Que hace:

- levanta la interfaz;
- asigna IP temporal al PC, por defecto `192.168.123.51/24`;
- genera `~/.config/tfg/cyclonedds-lab.xml`;
- escribe `~/.config/tfg/ros_lab.env`;
- desactiva `ROS_LOCALHOST_ONLY`;
- fija `RMW_IMPLEMENTATION=rmw_cyclonedds_cpp`;
- ejecuta `doctor_ros_lab_network.sh`;
- hace ping/ARP si pasas `--robot-ip`;
- si no pasas `--robot-ip`, prueba por defecto `192.168.123.18` y `192.168.123.161`;
- carga automaticamente el workspace ROS2 de Unitree si existe en `.deps/unitree/unitree_ros2/cyclonedds_ws/install/setup.bash`;
- ejecuta `ros2 topic list` y `ros2 node list` con timeout.

La IP configurada con `--host-cidr` es temporal. No queda persistida tras reiniciar.
Si no quieres que el script anada ninguna IP temporal, usa `--no-host-cidr`.

## 5. Si no sabes la interfaz

Puedes probar:

```bash
./scripts/preflight_go2_ethernet.sh --auto
```

Si hay varias interfaces, usa siempre la explicita:

```bash
./scripts/preflight_go2_ethernet.sh --interface "$TFG_GO2_INTERFACE"
```

## 6. Cargar entorno de laboratorio

Despues de generar la configuracion:

```bash
source ./scripts/source_unitree_go2_env.sh
./scripts/doctor_ros_lab_network.sh
```

Comprueba:

```bash
echo "$RMW_IMPLEMENTATION"
echo "$ROS_DOMAIN_ID"
echo "$CYCLONEDDS_URI"
echo "${ROS_LOCALHOST_ONLY:-<unset>}"
echo "${TFG_UNITREE_ROS2_SETUP_LOADED:-<unitree workspace no cargado>}"
```

Esperado:

```text
rmw_cyclonedds_cpp
0
file:///home/<usuario>/.config/tfg/cyclonedds-lab.xml
<unset>
```

## 7. Descubrimiento manual

Terminal 1:

```bash
source ./scripts/source_unitree_go2_env.sh
ros2 topic list
```

Terminal 2:

```bash
source ./scripts/source_unitree_go2_env.sh
ros2 node list
```

Topicos utiles a probar primero:

```bash
timeout -s KILL 10 ros2 topic list
timeout -s KILL 10 ros2 topic echo /sportmodestate
timeout -s KILL 10 ros2 topic echo /lf/sportmodestate
```

Si `topic list` no ensena nada pero el ping a `.18` y `.161` funciona, la red IP esta bien y el problema ya no es el cable: revisa dominio ROS, CycloneDDS, servicio ROS activo en el robot o namespace usado por Unitree.

Si aparecen topicos/nodos del robot, guarda evidencia:

```bash
ros2 topic list | tee var/go2_ethernet_logs/topics-confirmed.txt
ros2 node list | tee var/go2_ethernet_logs/nodes-confirmed.txt
```

## 8. Si no descubre el robot

Checklist:

1. El cable esta conectado y la interfaz aparece `UP`.
2. La IP del PC esta en la misma subred que el robot.
3. La IP del PC no pisa `192.168.123.18` ni `192.168.123.161`.
4. `ROS_LOCALHOST_ONLY` esta desactivado.
5. `CYCLONEDDS_URI` apunta al XML generado.
6. El XML fija la interfaz Ethernet correcta.
7. `ROS_DOMAIN_ID` coincide con el entorno esperado.
8. UFW no bloquea multicast.

Para abrir multicast si UFW esta activo:

```bash
sudo ufw allow in on "$TFG_GO2_INTERFACE" proto udp to 224.0.0.0/4
sudo ufw allow out on "$TFG_GO2_INTERFACE" proto udp to 224.0.0.0/4
sudo ufw reload
```

O deja que el preflight lo intente:

```bash
./scripts/preflight_go2_ethernet.sh --interface "$TFG_GO2_INTERFACE" --open-ufw
```

## 9. Evidencia

El preflight deja:

```text
var/go2_ethernet_logs/
var/host_audit/latest/go2_ethernet_summary.txt
var/host_audit/latest/go2_ethernet_summary.json
```

## 10. Siguiente paso

Cuando el descubrimiento funcione, ya se puede pasar a:

- listar topicos reales;
- validar la camara frontal desde el host Ubuntu con `go2_front_camera_rviz.sh`;
- abrir `go2_rviz_observability.sh` o el icono `RViz Bueno Camara` para ver TF, odom, cloud y camara en una sola sesion RViz;
- validar primero `probe_go2_observability.sh` antes de esperar `map`, `odom` o `tf` en RViz;
- abrir `run_go2_lab_safe_voice.sh` o el icono `V2 18 Go2 Lab Voz Segura` para probar voz/contrato sin permitir movimiento real;
- grabar `rosbag2`;
- probar adaptadores reales;
- ejecutar control solo si el robot esta asegurado y el supervisor de seguridad esta activo.

Para trabajo sin mapa del laboratorio, sigue tambien:

- [20_Go2_laboratorio_seguro_sin_mapa.md](20_Go2_laboratorio_seguro_sin_mapa.md)
