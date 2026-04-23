# Red y robot real

## Alcance

Esta pagina aplica a Ubuntu 22.04 nativo. No aplica a Windows Docker Desktop.

Para conexion directa por cable al Go2, usa tambien:

- [17_Go2_Ethernet_descubrimiento.md](17_Go2_Ethernet_descubrimiento.md)

## Politica

- `hw` y `hw-release` solo se homologan en Ubuntu nativo.
- `network_mode: host` queda reservado a integracion real.
- `RMW_IMPLEMENTATION=rmw_cyclonedds_cpp`.
- `ROS_DOMAIN_ID` debe estar fijado y documentado.
- si el host tiene varias NICs activas, no se asume descubrimiento DDS correcto sin evidencia.

## Preflight DDS minimo

### 1. Variables

```bash
echo "$ROS_DOMAIN_ID"
echo "$RMW_IMPLEMENTATION"
echo "$CYCLONEDDS_URI"
echo "${ROS_LOCALHOST_ONLY:-}"
```

Si usaste `ROS_LOCALHOST_ONLY=1` para smoke local en una sola maquina, desactivalo antes de red real:

```bash
unset ROS_LOCALHOST_ONLY
```

### 2. Interfaces y ruta por defecto

```bash
ip -brief addr
ip route
```

### 3. Multicast ROS 2

Terminal 1:

```bash
ros2 multicast receive
```

Terminal 2:

```bash
ros2 multicast send
```

### 4. UFW solo si falla

```bash
sudo ufw status
```

Si el multicast falla y UFW esta activo:

```bash
sudo ufw allow in proto udp to 224.0.0.0/4
sudo ufw allow in proto udp from 224.0.0.0/4
sudo ufw reload
```

### 5. Fijar interfaz con CycloneDDS si hace falta

```bash
python3 tools/network/render_cyclonedds_config.py --interface <tu-interfaz-real> --output ~/cyclonedds.xml --overwrite
export CYCLONEDDS_URI="file://$HOME/cyclonedds.xml"
```

Para Go2 por Ethernet, el helper recomendado es:

```bash
./scripts/preflight_go2_ethernet.sh --interface <interfaz-ethernet> --host-cidr <ip-pc/cidr> --robot-ip <ip-robot>
```

Ejemplo para el Go2 del laboratorio, con PCs del robot en `192.168.123.18` y `192.168.123.161`:

```bash
./scripts/preflight_go2_ethernet.sh \
  --interface enp3s0 \
  --host-cidr 192.168.123.51/24 \
  --robot-ip 192.168.123.18 \
  --robot-ip 192.168.123.161
```

## Auditoria nativa recomendada

```bash
./scripts/doctor_bootstrap_ready.sh
```

Esto deja evidencia en:

- `var/host_audit/latest/doctor_bootstrap_ready_summary.json`
- `var/diagnostics/bundles/latest.zip`

## Criterio minimo antes de `run_hw_release.sh`

- Ubuntu 22.04 nativo listo
- preflight DDS ejecutado
- interfaz real elegida o XML de CycloneDDS generado
- bundle de auditoria guardado
- login GHCR correcto

## Lo que sigue pendiente de prueba fisica

- latencia y estabilidad real hacia `Go2W`
- canales reales de `D1`
- validacion prolongada de red de laboratorio
- cierre de contratos reales con sistemas externos
