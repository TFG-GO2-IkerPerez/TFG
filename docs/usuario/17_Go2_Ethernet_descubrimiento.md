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
sudo ip link set enp2s0 up
sudo ip addr add 192.168.123.51/24 dev enp2s0
```

Si ya has puesto otra IP libre, como `192.168.123.32/24`, tambien sirve. Evita siempre `.18` y `.161`.

## 4. Preflight automatico recomendado

Ejemplo con interfaz explicita:

```bash
cd ~/TFG/TFG
./scripts/preflight_go2_ethernet.sh \
  --interface enp2s0 \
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
./scripts/preflight_go2_ethernet.sh --interface enp3s0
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
sudo ufw allow in on enp3s0 proto udp to 224.0.0.0/4
sudo ufw allow out on enp3s0 proto udp to 224.0.0.0/4
sudo ufw reload
```

O deja que el preflight lo intente:

```bash
./scripts/preflight_go2_ethernet.sh --interface enp2s0 --open-ufw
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
- grabar `rosbag2`;
- probar adaptadores reales;
- ejecutar control solo si el robot esta asegurado y el supervisor de seguridad esta activo.
