# Auditoria manual de simulacion HRI

## Alcance

Esta guia sirve para probar manualmente el motor HRI completo sin robot fisico.
La base por defecto se mueve realmente dentro de Gazebo mediante el perfil Go2
visual, `/cmd_vel`, `/odom` y Nav2. El brazo Z1 actua como proxy D1-T
exclusivamente simulado. Las camaras y ArUco siguen siendo mocks ROS explicitos
y sustituibles. TurtleBot3 solo queda disponible como fallback explicito.

No uses los iconos `V2 18` a `V2 21` durante esta auditoria: pertenecen al
perfil de laboratorio Go2.

## Preparacion

Desde el escritorio Ubuntu:

1. Pulsa `V2 00 Centro de Control`.
2. Espera a `[PASS] Demo lista`.
3. Comprueba que aparecen el panel web, Gazebo y RViz2.
4. Localiza `V2 05 PARADA SOFTWARE` antes de ordenar movimiento.

Alternativa desde terminal:

```bash
cd ~/TFG/TFG
./scripts/run_voice_nav2_demo.sh --backend whisper
```

La ruta tecnica determinista sin microfono usa:

```bash
./scripts/run_voice_nav2_demo.sh --backend mock
```

## Que debe verse

En Gazebo:

- Go2 visual dentro del laboratorio semantico, con Z1 como proxy D1-T simulado;
- paredes, pasillos, columnas y obstaculos;
- estaciones de carga, inspeccion, muestra y riesgo.
- objetos conversacionales locales: botella verde, pelota naranja, caja azul y
  boton rojo.

En RViz2:

- TF `map -> odom -> base_footprint`;
- laser `/scan`, plan Nav2 y trayectoria recorrida;
- etiquetas semanticas cortas;
- brazo D1 mock;
- camara orbital primaria y camara frontal/onboard auxiliar en directo;
- detecciones YOLO orbitales separadas de la geometria autoritativa simulada.

En el Centro de Control principal `http://127.0.0.1:8010/control`:

- texto reconocido;
- intencion y parametros;
- decision de seguridad;
- confirmacion previa a acciones sensibles;
- actividad reciente, entorno conocido y dialogo;
- boton rojo de parada logica/directa.

`http://127.0.0.1:8000/demo` queda como diagnostico tecnico del gateway, no
como interfaz principal de uso.

## Secuencia manual recomendada

Prueba una accion cada vez. Confirma solo cuando el panel haya interpretado la
intencion esperada.

### Lectura y voz

```text
robot, estado
robot, saca una foto
robot, captura camara externa
```

Resultado esperado: respuesta hablada con Piper, actividad registrada y cambio
visible en los mocks de camara sin movimiento de la base.

### Movimiento basico acotado

```text
robot, avanza medio metro
robot, gira izquierda 45 grados
robot, retrocede medio metro
robot para
```

Resultado esperado: desplazamiento visible en Gazebo y RViz2, trayectoria
actualizada y parada sin desmontar la sesion.

### Navegacion Nav2

```text
robot, ve a la estacion de carga
robot, vuelve al origen
robot, ve a la zona de inspeccion
```

Resultado esperado: plan Nav2 visible, movimiento hasta una zona conocida y
estado final claro.

### Acciones compuestas

```text
robot, inspecciona el vertido peligroso
robot, patrulla las zonas peligrosas
robot, explora el laboratorio
robot, aborta emergencia a zona segura
```

Resultado esperado: rutas de varios pasos, preempcion limpia y retorno a
`SAFE` cuando se solicite el aborto.

### Percepcion y brazo mock

```text
robot, busca el punto amarillo
robot, acercate al marcador aruco 23
robot, inspecciona el marcador 23
robot, prepara brazo
robot, cierra pinza
robot, abre pinza
robot, recoge brazo
robot, recoge la muestra del marcador aruco 23
```

Resultado esperado: cambios visibles y etiquetados como mock. No se debe
presentar esta parte como brazo o vision real.

## Parada y recuperacion

Para cortar cualquier movimiento sin cerrar la demo:

- pulsa el boton rojo del panel; o
- pulsa `V2 05 PARADA SOFTWARE`; o
- ejecuta:

```bash
cd ~/TFG/TFG
./scripts/emergency_stop_sim.sh
```

Para apagar la sesion completa usa `V2 13 Parar demo` o:

```bash
./scripts/stop_voice_nav2_demo.sh
```

## Auditorias automatizadas desde iconos

- `V2 06 Smoke movimiento`: movimiento medido por `/odom`.
- `V2 07 Smoke contrato visual`: camaras, brazo mock, navegacion y patrulla.
- `V2 08 Smoke stress seguridad`: geofence, preempcion, saturacion y rosbag.
- `V2 09 Smoke catalogo acciones`: contrato completo de acciones.
- `V2 10 Smoke mundo semantico`: generacion determinista del escenario.
- `V2 12 Estado ROS demo`: topics, servicio HRI y estado del adaptador.

Ejecuta `V2 06` antes que `V2 07` y deja `V2 08` para el final.

## Cambiar el escenario

El generador no es un editor grafico. Es reproducible y versionado:

```bash
cd ~/TFG/TFG
./scripts/generate_tfg_semantic_world.sh
./scripts/smoke_tfg_semantic_world.sh
```

Los iconos equivalentes son:

- `V2 14 Regenerar mundo y mapa`;
- `V2 15 Abrir mapas generados`;
- `V2 16 Abrir mundo Gazebo`.

Los artefactos principales estan en:

```text
config/gazebo/tfg_semantic_lab.world
config/gazebo/tfg_demo_stations.sdf
config/maps/tfg_semantic_demo.yaml
config/maps/tfg_semantic_demo_metadata.json
docs/assets/tfg_semantic_map_definitive.svg
```

La primera version de los objetos usa composiciones de primitivas SDF locales
con colisiones simples. No requiere Blender, Gazebo Fuel ni descargas en
runtime. Cuando existan escaneos o modelos reales del laboratorio se pueden
sustituir los visuales sin cambiar coordenadas, contratos HRI ni tests Nav2.
Los objetos no se hornean como paredes del mapa estatico: Gazebo les da
colision y el costmap local debe percibirlos mediante sensores. Esto permite
moverlos o sustituirlos mas tarde sin regenerar el mapa Nav2.

## Inspeccion tecnica

Para revisar el contrato y el grafo desde el navegador local:

```text
http://127.0.0.1:8000/api/action-contract
http://127.0.0.1:8000/api/assistant-graph
http://127.0.0.1:8000/api/environment
http://127.0.0.1:8000/api/metrics
```

Los logs de la sesion activa estan en:

```text
var/voice_nav2_demo/latest
```

El perfil RViz usa `Topic` para las dos vistas `rviz_default_plugins/Image` y
los nodos HRI usan `use_sim_time=true`. Esto mantiene camaras, TF y trayectoria
alineados con el reloj de Gazebo.
