# Cierre de fase: simulacion sin robot real

## Alcance cerrado

La fase cerrada corresponde al sistema HRI sin robot fisico:

- panel de voz y texto,
- router semantico cerrado,
- dialogo proactivo por grafo,
- affordances por objeto,
- `SafetySupervisor`,
- simulacion ROS2 Humble con Gazebo, Nav2 y RViz2,
- mocks ROS sustituibles de camaras, ArUco y brazo D1,
- TTS local Piper o fallback textual,
- smokes y evidencia repetible.

No se declara cerrado el Go2 real. El robot fisico queda para un goal futuro
con acceso al laboratorio, supervisor, zona medida, parada fisica y adaptador
Unitree homologado.

## Evidencia ejecutada

Validacion offline agregada:

```text
./scripts/validate_hri_offline_release.sh
PASS: /home/tfgold/TFG/TFG/var/hri_offline_release/20260531-130114
```

Validacion de simulacion sin robot:

```text
./scripts/run_voice_nav2_demo.sh --backend mock --headless --no-browser
PASS: /home/tfgold/TFG/TFG/var/voice_nav2_demo/20260531-130331

./scripts/smoke_tfg_semantic_world.sh
PASS: mundo con 8 estaciones, 7 obstaculos y perimetro fisico

./scripts/smoke_voice_nav2_action_catalog.sh
PASS: 23 acciones auditadas aceptadas y publicadas en ROS

./scripts/smoke_voice_nav2_contract.sh
PASS: movimiento Nav2, camaras mock y brazo mock sustituible

./scripts/smoke_voice_nav2_stress.sh
PASS: /home/tfgold/TFG/TFG/var/rosbags/20260531-130742-stress
```

## Que se puede demostrar sin robot

- Usuario no experto da una frase o usa la interfaz.
- El sistema reconoce la intencion y muestra parametros.
- El grafo HRI propone, aclara o bloquea segun el objeto.
- La accion segura se confirma.
- La base se mueve realmente en Gazebo/Nav2.
- RViz2 muestra escena, TF, estado, estaciones, mocks y trayectoria.
- El boton de parada extrema corta el flujo y publica parada logica.
- Las acciones de vision y brazo se ejecutan como mocks ROS explicitamente
  etiquetados para sustitucion futura.

## Frontera no cerrada

Queda fuera de esta fase:

- movimiento real del Go2,
- mapa real del laboratorio,
- geofence fisico medido,
- parada fisica validada,
- adaptador Unitree de locomocion,
- integracion real del D1,
- vision real inteligente sobre camaras del robot.

El valor de esta separacion es que la demo sin robot queda estable y defendible
sin contaminarla con permisos fisicos no homologados.
