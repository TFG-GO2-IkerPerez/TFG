# Banco funcional de voz, navegacion y simulacion

> Nota: este documento describe el panel `/demo` (puerto 8000), que quedo como
> **panel HRI avanzado interno**, no como interfaz principal. La UI principal del
> producto es el **Centro de Control** (`/control`, puerto 8010, icono
> `V2 00 Centro de Control`); ver `docs/usuario/36_Centro_Control_TFG.md`. El
> panel `/demo` se abre con los iconos `V2 23 Demo voz real avanzada` y
> `V2 24 Panel HRI avanzado`, y el microfono funciona por pulsacion
> (click-to-talk): un clic graba, otro envia.

## Objetivo

Validar graficamente que el sistema ya tiene una cadena HRI conectada a una
ejecucion ROS real en simulacion. La pantalla web no sustituye al simulador: es
el panel de voz, interpretacion, seguridad y confirmacion. La actuacion se
ejecuta y se observa en `RViz2` y `Gazebo` con el perfil visual Go2 por defecto
y Nav2 sobre una base diferencial oculta.

```text
microfono o texto
-> FastAPI voice_gateway
-> ASR
-> parser de intencion
-> supervisor de seguridad
-> autoejecucion acotada si SIMULATION y candidato listo
-> task_manager
-> adaptador ROS HRI -> base diferencial oculta/Nav2 -> visual Go2
-> RViz2/Gazebo
-> trazas y reporte
```

Este banco no mueve hardware real. La movilidad ocurre dentro de Gazebo: una
base diferencial oculta recibe la velocidad por la cadena fail-closed
`/cmd_vel -> nav2_collision_monitor -> /cmd_vel_safe` (solo escucha
`/cmd_vel_safe`) u objetivos Nav2, y publica `/odom`, `/scan` y TF. El perfil
`go2_visual` la cubre con mallas oficiales Unitree Go2; sus patas son visuales,
sin colision, y no simulan dinamica cuadrupeda. La camara orbital externa mock es
la referencia visual primaria; la camara frontal del Go2 solo es auxiliar y
diagnostica. Ambas se publican como interfaces ROS simuladas.

El brazo es una aproximacion visual con mallas oficiales Unitree Z1 para
representar D1-T exclusivamente en simulacion, ya que no se ha confirmado un
CAD o URDF publico D1-T. No valida geometria exacta, cinematica ni dinamica
D1-T. No se instala ni conecta al Go2 real y permanece bloqueado en cualquier
perfil de hardware.

Ventanas que deben estar abiertas:

```text
http://127.0.0.1:8010/control
RViz2
Gazebo
```

`http://127.0.0.1:8000/demo` se conserva como panel diagnostico manual del
gateway. `run_voice_nav2_demo.sh` ya no lo abre automaticamente: la interfaz
de uso, grabacion y arranque es el Centro de Control en
`http://127.0.0.1:8010/control`.

El panel web muestra:

- texto reconocido por microfono;
- intencion robotica prevista;
- parametros extraidos;
- decision de seguridad;
- entorno conocido por HRI;
- bloque `Herramientas operativas` con los iconos `V2 ...` instalados directamente en el escritorio Ubuntu;
- lista viva de lanzadores, smokes, mapas, logs y modo Go2 seguro desde `GET /api/operator-launchers`;
- matriz viva de acciones disponibles, habilitables y bloqueadas por perfil desde `GET /api/action-availability`;
- ejecucion automatica de ordenes simuladas listas y permitidas; la UI conserva
  la previsualizacion y solo pregunta si falta informacion o existe ambiguedad;
- boton rojo `PARADA ROJA` para cortar la accion sin iniciar una ruta nueva;
- payload tecnico y actividad reciente.

RViz2/Gazebo muestran:

- Go2 visual por defecto sobre base diferencial oculta;
- mapa/TF/odom segun Nav2;
- objetivo `NavigateToPose`;
- movimiento por la cadena `/cmd_vel -> collision_monitor -> /cmd_vel_safe` o Nav2;
- escenario semantico abierto con zona segura, inspeccion critica, muestra, carga de bateria, vertido peligroso, objetos interactuables y rutas guiadas;
- plan Nav2, laser, coste, TF y trayectoria recorrida;
- brazo visual Z1/D1-T aproximado y estado de agarre simulado;
- camara orbital externa mock primaria y camara frontal Go2 mock auxiliar como topics ROS de imagen.
- geofence software, velocity clamp y estado de abort seguro.
- parada logica/directa de simulacion: endpoint `/api/emergency-stop` y pulsos `Twist` cero sobre `/cmd_vel` desde script.

RViz usa etiquetas cortas (`Z23`, `A1`, `BAT`, `SAFE`, `HAZ-5`, `LAB`, `P32`, `Y40`) para evitar solapes. Los nombres largos y la semantica completa quedan en el panel web, `/api/environment` y `config/maps/tfg_semantic_demo_metadata.json`.

## Entorno recomendado

Ruta recomendada para casa si tienes la Ubuntu nativa encendida:

- Ubuntu 22.04 nativo.
- Ejecutar `run_voice_nav2_demo.sh` desde el escritorio Ubuntu local.
- Compartir pantalla con navegador + RViz2 + Gazebo.

Ruta de contingencia si solo esta disponible Windows:

- Windows + Docker Desktop.
- `run_voice_demo.ps1` para validar HRI y panel, pero sin RViz/Gazebo real.
- Esta ruta sirve para desarrollar voz y contrato HRI, pero no sustituye la ruta de simulacion con Gazebo/RViz.

## Lanzamiento recomendado en Ubuntu

Desde el escritorio Ubuntu local:

```bash
cd ~/TFG/TFG
TFG_SUDO_PASSWORD='<password sudo>' ./scripts/configure_ros_sim_network.sh --auto
./scripts/run_voice_nav2_demo.sh --backend whisper --robot-profile go2_visual --scenario lab_semantic
```

El escenario puede elegirse sin editar archivos versionados:

```bash
./scripts/run_voice_nav2_demo.sh --backend whisper --scenario lab_interaction
```

Seleccion explicita de apariencia:

```bash
# Perfil por defecto con mallas oficiales Go2.
./scripts/run_voice_nav2_demo.sh --backend whisper --robot-profile go2_visual --scenario lab_semantic

# Fallback visual TurtleBot anterior.
./scripts/run_voice_nav2_demo.sh --backend whisper --robot-profile turtlebot_legacy --scenario lab_semantic
```

Ambos perfiles usan el mismo mapa, Nav2, collision monitor y base diferencial.
La opcion solo cambia la presentacion del robot y el
`robot_state_publisher`; no cambia a un runtime fisico. El launcher fuerza
`TFG_TARGET_MODE=SIMULATION`, transporte `audit_log` y flags reales a `0`.

Opciones:

| Escenario | Uso recomendado |
|---|---|
| `lab_basic` | explicacion inicial y regresion visual rapida |
| `lab_semantic` | mapa conocido tecnico para zonas, rutas cerradas y regresion Nav2 |
| `lab_obstacles` | Nav2, pasillos, geofence, costmaps y recovery |
| `lab_interaction` | botella, pelota, caja, boton y camaras mock |
| `lab_discovery` | flujo principal de producto: laboratorio abierto, inventario inicial y acciones sobre objetos descubiertos |
| `lab_office` | oficina navegable con mobiliario, estaciones y objetos HRI del catalogo estable |
| `lab_stress` | objetivo imposible y pruebas severas |

Cada arranque genera su SDF y mapa Nav2 en
`var/generated_scenarios/<scenario>/`. Gazebo, RViz y Nav2 reciben el mismo
escenario seleccionado; los assets versionados de `config/` quedan como
referencia estable.

El selector operativo debe tratarse como dinamico: el Centro de Control
reconstruye sus opciones con todos los escenarios que devuelve el estado
`commands.scenarios`, por lo que la lista visible no debe copiarse a mano en
esta guia. En el registro actual estan `lab_basic`, `lab_semantic`,
`lab_obstacles`, `lab_interaction`, `lab_discovery`, `lab_office` y
`lab_stress`. `lab_office` es la oficina interactiva con mobiliario y el
catalogo completo de objetos HRI estable.

Para auditar el inventario de `lab_discovery` sin abrir Gazebo:

```bash
python3 tools/preview_lab_discovery_inventory.py --seed 77 --min-objects 8 --max-objects 8
```

El modo usa objetos alrededor del robot, sin paredes centrales ni obstaculos
inertes. El objetivo es probar el flujo final de robot real: inventario
semantico inicial, aclaracion si hay dos objetos parecidos y ejecucion de
affordances segun clase de objeto. La observacion orbital es estatica y el
barrido 360 no se ejecuta por defecto ni forma parte del arranque normal; solo
se ofrece un barrido LiDAR explicito y acotado como recuperacion si falta
cobertura o validacion horizontal.
El inventario canonico fuerza casos utiles:
dos pelotas para desambiguacion, taza como objeto fragil y persona como entidad
social sin aproximacion automatica.

La herramienta manual `generate_tfg_semantic_world.sh` genera tambien un
preview SVG filtrado. Para salidas custom queda junto al mapa como
`tfg_semantic_map_preview.svg`; la referencia versionada de `lab_semantic`
permanece en `docs/assets/tfg_semantic_map_definitive.svg`.

Esto arranca de forma controlada:

1. `gzserver` y el servicio `gazebo_ros_factory`, con el mundo local `config/gazebo/tfg_semantic_lab.world`.
2. Go2 visual sobre la base diferencial oculta y el escenario generado en
   `var/generated_scenarios/<scenario>/tfg_demo_stations.sdf`.
3. `robot_state_publisher` propio sin prefijo de frames y Nav2 sobre `var/generated_scenarios/<scenario>/maps/tfg_semantic_demo.yaml`.
4. `voice_orchestrator` y `turtlebot_hri_adapter`.
5. RViz2 con `config/rviz/voice_nav2_sim_demo.rviz` y el cliente visual Gazebo, una vez validado el backend.
6. Voice Gateway en Docker host-network.
7. Centro de Control en `http://127.0.0.1:8010/control`; el gateway queda
   disponible en `/demo` solo para diagnostico manual.

`Levantar todo` del Centro de Control solicita este mismo arranque mediante
`POST /api/control/start-simulation` con el escenario seleccionado. El boton
no equivale a readiness: solo se anuncia disponibilidad cuando el estado del
runtime es `ready`, la operacion esta `running`, el modo es `SIMULATION`, el
gateway responde, el ASR esta disponible y el interprete semantico esta listo
y es utilizable offline. Antes de esos gates la UI muestra el estado de
arranque y no debe presentar la demo como disponible.

El lanzador no debe considerarse correcto solo porque abra ventanas. Antes de declarar `[PASS] Demo lista`, verifica que:

- el Go2 visual existe dentro de Gazebo y no muestra las ruedas ocultas;
- `/odom` publica datos;
- la base diferencial de Gazebo esta suscrita a `/cmd_vel_safe`, la salida
  filtrada del collision monitor;
- CycloneDDS esta activo en `ROS_DOMAIN_ID=42`;
- los topics visuales `/tfg/sim_demo/scene`, `/tfg/sim_demo/arm_mock`, `/tfg/sim_demo/d1_mock/joint_states` y camaras mock publican;
- el gateway HTTP responde.

Dentro de `/demo`, el bloque `Herramientas operativas y laboratorio` ya no es texto fijo: consume `/api/operator-launchers` y muestra los comandos versionados para abrir RViz, Gazebo, smokes, mapas, logs, parada logica/directa y perfil Go2 seguro. El navegador no ejecuta comandos locales; los copia o precarga frases de voz para mantener una frontera clara entre interfaz web, escritorio Ubuntu y robot real.

El panel de actividad HRI muestra los eventos recientes del runtime con su fase
real (`accepted`, `navigating`, `interacting`, `completed`, `failed`,
`blocked`, `canceled` o `emergency_stopped`). El mensaje publico de resultado
solo se consolida cuando `/tfg/hri/action_state` llega a una fase terminal;
una respuesta de aceptacion o de despacho significa que la accion sigue en
curso.

El bloque `Acciones disponibles y bloqueadas ahora` consume `/api/action-availability`. El selector `SIMULATION/LAB_SAFE/LAB_MICRO/HARDWARE` actua ahi como filtro visual: permite ver que una accion existe en simulacion, pero queda bloqueada o gated en laboratorio real sin cambiar variables de entorno ni habilitar hardware.

Cada accion visible incluye ahora una guia operativa corta:

- nivel de riesgo o decision (`low_read_only`, `medium_motion`, `medium_navigation`, `high_arm`, `blocked_by_profile`);
- siguiente paso recomendado para el operador;
- requisitos minimos antes de ejecutarla;
- frase de voz sugerida.

Esto evita tener que abrir el JSON durante la demostracion: si seleccionas `LAB_SAFE`, la consola explica por que `go_to_pose` o `move_forward` no deben usarse todavia en el Go2 real y que requisito falta para pasar a `LAB_MICRO` o a un perfil mapeado.

El dominio `42` aisla la demostracion del descubrimiento de laboratorio. Para que RViz, los smokes y otras herramientas abiertas despues del arranque puedan descubrir el grafo, la ruta oficial usa CycloneDDS sobre la interfaz de red activa (`ROS_LOCALHOST_ONLY=0`). Si UFW esta habilitado, `configure_ros_sim_network.sh --auto` permite multicast DDS solo en esa interfaz; es necesario para que participantes abiertos tarde vean Gazebo/Nav2. La conexion posterior al Go2 se hace con el entorno de laboratorio; no se reutiliza este dominio como configuracion del robot real.

La carga de Gazebo se hace con modelos locales. El mundo base solo aporta suelo y luz; el perimetro del geofence, los objetos, los obstaculos propios de cada escenario y las estaciones se generan desde el mismo catalogo que produce el mapa Nav2. No se importan activos externos sin licencia compatible y procedencia verificable. En `lab_semantic` los corredores centrales quedan abiertos para que la demo de voz, objetos y rutas guiadas no dependa de sortear paredes inertes. Los pasillos y obstaculos severos se prueban en `lab_obstacles` y `lab_stress`. Esto evita que Gazebo muestre una geometria y RViz/Nav2 planifiquen sobre otra.
La pose inicial se publica durante la activacion de AMCL, antes de esperar comandos Nav2, para que el arbol `map -> odom -> base_link` quede disponible desde el arranque.
Gazebo GUI y RViz se abren al final del bringup, despues de validar `/odom`, Nav2 y los topics HRI. Esta secuencia evita que equipos que renderizan por CPU retrasen el spawn y produzcan un falso fallo de arranque.
Si `glxinfo` detecta `llvmpipe`, el launcher selecciona automaticamente `config/rviz/voice_nav2_sim_demo_software.rviz`: conserva robot, TF, laser, plan, trayectoria, estaciones, brazo y camaras, pero no carga los mapas raster que disparan el error GLSL del renderer software. En una maquina acelerada mantiene el perfil completo con mapas/costmap.
Los procesos Gazebo/Nav2/RViz se desacoplan del terminal de arranque, por lo que el launcher puede cerrar su consola sin apagar la escena. Al sustituir una orden activa, el adaptador cancela el objetivo Nav2 anterior antes de despachar el nuevo para evitar actuadores en conflicto.

Si has modificado el codigo del gateway y necesitas reconstruir su imagen:

```bash
./scripts/run_voice_nav2_demo.sh --backend whisper --rebuild-gateway
```

En uso diario el launcher reutiliza la imagen disponible y arranca mas rapido.

Para parar:

```bash
./scripts/stop_voice_nav2_demo.sh
```

Para cortar movimiento sin desmontar la demo:

```bash
./scripts/emergency_stop_sim.sh
```

El endpoint `POST /api/emergency-stop` intenta publicar `geometry_msgs/msg/Twist` cero en `/cmd_vel` desde el gateway ROS y despues envia la accion `stop` al orquestador HRI. El script `emergency_stop_sim.sh` repite ese corte desde fuera del navegador como segunda capa. No equivale a `emergency_abort_to_safe_zone`: no ordena navegar a la zona segura despues de detener.

El estado de percepcion SIM se mantiene con un heartbeat de un segundo desde la
camara orbital. Republica salud e inventario a partir del ultimo frame; si este
no es fresco, el panel debe comunicarlo y no inventar una observacion. Es una
señal de disponibilidad de simulacion, no una prueba de sensor o percepcion
fisicos.

Para validar que una orden realmente mueve el robot simulado:

```bash
./scripts/smoke_voice_nav2_motion.sh
```

El smoke envia `robot, avanza medio metro` al gateway, lee `/odom` antes y despues en el plano `x,y`, y exige una banda segura de `0.40` a `0.70 m`. Las acciones basicas se cierran por odometria, no por tiempo de pared, para conservar la distancia aunque Gazebo renderice lentamente.

Para validar el contrato completo visible:

```bash
./scripts/smoke_voice_nav2_contract.sh
```

Ese smoke exige topics de escenario, brazo y camaras; solicita una captura de la camara orbital externa, coloca el brazo mock en posicion preparada, mide una navegacion nombrada, fuerza un retorno medido a `SAFE`, inicia/preempta una patrulla de forma controlada y completa la recogida mock sobre ArUco tras aproximarse con Nav2. Las secuencias agresivas quedan reservadas al smoke de stress.

Para validar stress de seguridad y regresion:

```bash
./scripts/smoke_voice_nav2_stress.sh
```

Este smoke comprueba tipos ROS estandar de camaras y `JointState`, movimiento medido, navegacion a zona segura e inspeccion, patrulla de zonas peligrosas, abort prioritario con llegada verificada por `/odom`, bloqueo por geofence, objetivo encerrado que Nav2 no puede alcanzar, racha de cinco ordenes contradictorias y una grabacion `rosbag2` corta del dominio `42`.

Para auditar el catalogo completo:

```bash
./scripts/smoke_voice_nav2_action_catalog.sh
```

Para comprobar que el mundo semantico se regenera de forma determinista:

```bash
./scripts/smoke_tfg_semantic_world.sh
```

La herramienta de generacion no es una aplicacion grafica. Es el script reproducible `tools/sim_world_generator.py`, invocado por `scripts/generate_tfg_semantic_world.sh`. Genera:

- `config/gazebo/tfg_demo_stations.sdf`;
- `config/gazebo/tfg_semantic_lab.world`;
- `config/maps/tfg_semantic_demo.yaml`;
- `config/maps/tfg_semantic_demo.pgm`;
- `config/maps/tfg_semantic_demo_metadata.json`.

## Iconos `V2` en el escritorio Ubuntu

La ruta mas simple es instalar los accesos directos preparados:

```bash
cd ~/TFG/TFG
./scripts/install_v2_visualizacion_desktop.sh
```

Tambien puede lanzarse con:

```bash
make voice-nav2-desktop
```

Esto limpia accesos antiguos de la pila anterior y crea en el escritorio Ubuntu iconos funcionales con prefijo `V2`:

- `V2 23 Demo voz real avanzada`: arranca panel, Gazebo, RViz2, Nav2, adaptador HRI y `faster-whisper` para el microfono.
- `V2 24 Panel HRI avanzado`: abre `http://127.0.0.1:8000/demo`.
- `V2 02 Abrir RViz demo`: abre RViz2 con el perfil preparado de mapa, Nav2, estaciones, camaras y D1 mock.
- `V2 03 Abrir Gazebo cliente`: abre el cliente Gazebo contra el servidor ya arrancado.
- `V2 04 Abrir visualizadores`: abre RViz2 y Gazebo si se cerraron las ventanas.
- `V2 05 PARADA SOFTWARE`: ejecuta `scripts/tfg_emergency_stop.sh`, que selecciona la ruta activa del Centro de Control o del gateway y usa el fallback de `Twist` cero en simulacion solo cuando el ultimo modo no es `HARDWARE`. No es un E-stop fisico certificado.
- `V2 06 Smoke movimiento`: verifica que una orden llegue hasta Gazebo y cambie `/odom`.
- `V2 07 Smoke contrato visual`: prueba camaras, brazo mock, navegacion nombrada, patrulla y recogida mock.
- `V2 08 Smoke stress seguridad`: prueba geofence, abort, saturacion de ordenes y `rosbag2`.
- `V2 09 Smoke catalogo acciones`: audita las 23 acciones permitidas del contrato HRI.
- `V2 10 Smoke mundo semantico`: valida generacion SDF/mapa.
- `V2 11 Abrir logs`: abre `var/voice_nav2_demo/latest`.
- `V2 12 Estado ROS demo`: muestra servicios, topicos y estado publicado por el adaptador.
- `V2 13 Parar demo`: cierra Docker, Gazebo, RViz2, Nav2 y procesos auxiliares.
- `V2 14 Regenerar mundo y mapa`: ejecuta `scripts/generate_tfg_semantic_world.sh` y `smoke_tfg_semantic_world.sh`.
- `V2 15 Abrir mapas generados`: abre `config/maps` con `.yaml`, `.pgm` y metadata.
- `V2 16 Abrir mundo Gazebo`: abre `config/gazebo` con el SDF del escenario.
- `V2 17 Lanzar demo tecnica sin micro`: usa backend `mock` para texto y smokes deterministas; no transcribe audio capturado.
- `V2 22 Elegir escenario simulacion`: abre el selector de escenarios registrados; actualmente incluye `lab_basic`, `lab_semantic`, `lab_obstacles`, `lab_interaction`, `lab_discovery`, `lab_office` y `lab_stress`.

Los accesos se colocan directamente en el escritorio porque GNOME Files puede abrir como texto un `.desktop` que se encuentre dentro de una subcarpeta incluso estando marcado como confiable.

Secuencia recomendada:

1. abrir `V2 23 Demo voz real avanzada`;
2. esperar literalmente a `[PASS] Demo lista`;
3. abrir o traer al frente navegador, Gazebo y RViz2;
4. usar el panel de voz;
5. si una ventana se cierra, reabrirla con `02`, `03` o `04`;
6. si quieres cortar una accion sin apagar todo, pulsar `V2 05 PARADA SOFTWARE` o el boton rojo de la web;
7. si algo no se ve, ejecutar `06 Smoke movimiento` y `07 Smoke contrato visual`;
8. si quieres evidencia fuerte de seguridad, ejecutar `08 Smoke stress seguridad`;
9. si quieres mostrar auditoria de alcance, ejecutar `09 Smoke catalogo acciones`;
10. si quieres mostrar la herramienta de generacion, abrir `14 Regenerar mundo y mapa`;
11. cerrar con `13 Parar demo`.

Para cambiar de mapa durante una sesion de pruebas, cerrar primero con
`V2 13 Parar demo` y abrir `V2 22 Elegir escenario simulacion`.

Si solo quieres validar sin abrir GUI:

```bash
./scripts/run_voice_nav2_demo.sh --backend mock --headless --no-browser
```

Este modo no transcribe la voz recogida por el navegador. Es la ruta determinista de texto y smokes. Para hablar por microfono se debe usar `--backend whisper` o `V2 23 Demo voz real avanzada`; si se abre el panel en modo `mock`, la interfaz deshabilita la grabacion e indica el motivo.

## Lanzamiento rapido en Windows

```powershell
cd C:\TFG\TFG
.\scripts\run_voice_demo.ps1
```

El script:

1. levanta `ros-mock-stack`,
2. levanta `voice-gateway-mock`,
3. ejecuta la campania `voice_simulation_audio_demo`,
4. deja `/demo` disponible para diagnostico manual; no abre una interfaz de
   producto adicional,
5. deja el informe en `var/mock_reports/latest.json`.

Esta ruta no abre RViz/Gazebo. Es util para validar el contrato, pero la validacion visual completa debe hacerse en Ubuntu.

Para no abrir navegador:

```powershell
.\scripts\run_voice_demo.ps1 -NoBrowser
```

### Modo micro real local en Windows

```powershell
.\scripts\run_voice_demo.ps1 -Backend whisper
```

Este modo mantiene la misma pantalla visual, pero el boton de microfono usa
`faster-whisper` dentro del contenedor. El modelo debe prepararse antes de
arrancar; el runtime tiene las descargas desactivadas y nunca espera a la red
durante una orden. La campania automatica usada para precargar actividad es
`voice_visual_demo_text`, porque los audios sinteticos del runner solo son
validos para `mock`.

### Modo OpenAI opcional

```powershell
$env:OPENAI_API_KEY="<clave>"
.\scripts\run_voice_demo.ps1 -Backend openai
```

Este modo usa `VOICE_GATEWAY_TRANSCRIBER=openai` y el modelo indicado por `VOICE_GATEWAY_OPENAI_TRANSCRIBE_MODEL`. Si no hay clave, red o cuota, no es bloqueo del TFG: vuelve a `mock` o `whisper`.

Para parar:

```powershell
.\scripts\down_tfg_stack.ps1
```

## Lanzamiento rapido en Ubuntu

```bash
cd ~/TFG/TFG
bash ./scripts/run_voice_demo.sh
```

Este comando es equivalente a la ruta Windows y solo valida HRI. Para simulacion con RViz/Gazebo usa:

```bash
./scripts/run_voice_nav2_demo.sh --backend whisper
```

El launcher calcula una huella del codigo que entra en la imagen release. Si el
repo cambia tras un `git pull`, reconstruye automaticamente el gateway antes de
arrancarlo. `--rebuild-gateway` queda disponible para forzar una reconstruccion,
pero ya no es necesario recordarlo para evitar reutilizar una imagen obsoleta.
La actualizacion diaria usa `build_docker_stack.sh --release-only`: conserva las
capas base, Unitree y desarrollo ya instaladas y recompila solo la imagen
release. Si falta alguna base, el propio builder vuelve al build completo de
instalacion fria. Durante una reconstruccion el launcher publica un latido con
la ultima linea del log cada `TFG_GATEWAY_BUILD_HEARTBEAT_SECONDS` segundos
(`15` por defecto) y aborta al superar `TFG_GATEWAY_BUILD_TIMEOUT_SECONDS`
(`1200` por defecto).

## Contrato de acciones actual

Endpoint:

```text
http://127.0.0.1:8000/api/action-contract
```

Acciones ya contempladas:

- `stop`: parada de sistema.
- `move_forward`, `move_backward`, `turn_left`, `turn_right`: movimiento basico acotado.
- `go_to_pose`: objetivo `Nav2 NavigateToPose` ya ejecutado en simulacion; pendiente de adaptador Go2 real.
- `return_home`: vuelta al origen.
- `patrol_route`: ruta de inspeccion o seguridad con varios objetivos Nav2.
- `patrol_hazardous_zones`: ruta compuesta por inspeccion critica, vertido peligroso, laberinto y zona segura con dwell-time acotado.
- `explore_environment`: ruta semantica de exploracion mock; sustituible por Frontier-Based Exploration real.
- `emergency_abort_to_safe_zone`: preempcion prioritaria, STOP y navegacion a zona segura.
- `/api/emergency-stop`: parada logica/directa de simulacion; usa `stop`, cancela flujo y no planifica ruta nueva.
- `inspect_hazard_zone`: navegacion a vertido peligroso e inspeccion visual mock.
- `go_to_charging_station`: navegacion a la zona de carga de bateria.
- `find_visual_target`: busqueda visual mock de objetivo amarillo y aproximacion por Nav2.
- `report_status`: lectura de estado sin movimiento.
- `take_snapshot`: una foto dirigida aproxima primero el Go2 y conserva el frame
  frontal simulado; una captura general puede usar la vista disponible sin
  inventar un desplazamiento. La orbital mantiene el inventario global.
- `approach_marker`: aproximacion Nav2 a marcador ArUco mock; futuro topic de percepcion real.
- `inspect_marker`: inspeccion asociada a marcador y estado visual D1 mock; futuro brazo/MoveIt.
- `push_object`, `press_button`, `grasp_object`: interacciones mock con una
  aproximacion Nav2/standoff observable antes de la fase de contacto o gesto,
  transicion visible del objeto, boton o efector y `action_state` terminal.
- `pick_marker_object`: ciclo de aproximacion y agarre basico mock sobre marcador;
  demuestra cinematica, no fuerza ni contacto fisico.
- `arm_ready`, `arm_stow`, `gripper_open`, `gripper_close`: acciones basicas de brazo.
- `status`: alias historico; la accion nueva expuesta es `report_status`.

Politica de seguridad:

- comando desconocido: bloqueado;
- movimiento largo: limitado o bloqueado segun distancia y escenario;
- navegacion autonoma simulada: autoejecucion solo con candidato listo,
  runtime libre y `SafetySupervisor` favorable;
- objetivo fuera del geofence: bloqueado antes de ejecutar;
- comandos manuales: limitados por distancia, odometria y velocity clamp en el adaptador;
- abort a zona segura: permitido siempre y con preempcion prioritaria;
- brazo: autoejecucion solo en simulacion; bloqueado en cualquier modo real;
- camara/snapshot: permitido por ser lectura;
- stop: permitido siempre.

## Flujo de uso

1. Abre el lanzador de escritorio `V2 23 Demo voz real avanzada` o ejecuta `./scripts/run_voice_nav2_demo.sh --backend whisper`.
2. Espera a que aparezcan Gazebo, RViz2 y el navegador.
3. En el panel web, pulsa el boton de microfono para grabar y pulsalo de nuevo para enviar (click-to-talk) y di una frase.
4. Comprueba en pantalla el texto reconocido.
5. Comprueba la accion prevista y los parametros mientras el sistema la envia
   automaticamente si esta lista y permitida.
6. Si el robot pregunta por una ambiguedad, responde por voz con una de las
   opciones propuestas; no uses un boton de confirmacion rutinario.
7. Mira RViz/Gazebo para ver el movimiento o el objetivo.

Nota practica de audio:

- el navegador debe estar abierto en el escritorio Ubuntu con
  `http://127.0.0.1:8010/control`;
- si abres el panel desde Windows contra la IP de Ubuntu, el navegador puede bloquear el microfono por no ser un contexto seguro;
- al dar permiso de microfono, el panel muestra el dispositivo elegido por el navegador;
- si quieres usar un micro concreto, seleccionalo en la configuracion de sonido de Ubuntu o en el selector de permisos del navegador antes de grabar.

## Campania de demo

Nombre:

```text
voice_simulation_audio_demo
```

Incluye:

- estado inicial,
- snapshot orbital externo,
- navegacion a `x=1, y=2` validada y autoejecutada en simulacion,
- aproximacion a ArUco 23,
- inspeccion de ArUco 23,
- vuelta al origen,
- stop por audio mock.

Ejecutar solo la campania:

```powershell
.\scripts\run_mock_scenarios.ps1 -Campaign voice_simulation_audio_demo
```

Para backends de micro real o cloud, usar la variante sin audio sintetico:

```powershell
.\scripts\run_mock_scenarios.ps1 -Campaign voice_visual_demo_text
```

## Backends de voz

### Camino estable de demo

- `VOICE_GATEWAY_TRANSCRIBER=faster_whisper`: recomendado para hablar por microfono sin depender de API cloud.
- `VOICE_GATEWAY_TRANSCRIBER=mock`: permite probar parser, seguridad y ejecucion mediante texto/smokes; no transcribe el microfono.

Parametros utiles de `faster_whisper`:

- `VOICE_GATEWAY_FASTER_WHISPER_MODEL=small`: equilibrio razonable para demo en CPU.
- `VOICE_GATEWAY_FASTER_WHISPER_VAD_FILTER=1`: filtra silencios y reduce basura en frases cortas.
- `VOICE_GATEWAY_FASTER_WHISPER_BEAM_SIZE=5`: mejora reconocimiento a costa de algo mas de latencia.
- `VOICE_GATEWAY_FASTER_WHISPER_INITIAL_PROMPT`: contexto de comandos roboticos en espanol para reducir errores de transcripcion.

### Camino cloud opcional

- `VOICE_GATEWAY_TRANSCRIBER=openai`
- `OPENAI_API_KEY=<clave>`
- `VOICE_GATEWAY_OPENAI_TRANSCRIBE_MODEL=gpt-4o-mini-transcribe`

## Salida hablada del asistente

La voz de respuesta no es una demo separada: forma parte del flujo HRI. La configuracion recomendada es:

- `VOICE_GATEWAY_TTS_BACKEND=piper`: Piper local offline en Ubuntu.
- Si Piper no esta disponible, el Centro de Control muestra la respuesta como texto y no reproduce voz automatica del navegador.

Instalacion y validacion:

```bash
./scripts/bootstrap_ubuntu_tts_piper.sh
./scripts/doctor_ubuntu_tts.sh
./scripts/smoke_tts_gateway.sh
```

En el Centro de Control, la voz automatica intenta usar Piper si esta disponible. Si no hay audio generado, la respuesta queda visible como texto y no se dispara el TTS del navegador. El altavoz interno del Go2 no se usa en esta fase.

Este backend usa la API de transcripcion de OpenAI. No es obligatorio para la simulacion. Si falla por red, cuota o credenciales, la demo vuelve a `mock` o `faster_whisper`.

### Cuenta y API key

ChatGPT Plus no incluye automaticamente acceso a la API de OpenAI. Para usar `-Backend openai` necesitas una API key de <https://platform.openai.com/> con billing/creditos activos. Si no quieres pagar API, usa `-Backend whisper`.

El archivo local para pegar claves es:

```text
C:\TFG\TFG\.env
```

En Ubuntu sera:

```text
~/TFG/TFG/.env
```

Ese archivo no se sube a Git. La plantilla versionada es `.env.example`.

### Gemini opcional para interpretacion semantica

Gemini no sustituye al parser cerrado ni al `SafetySupervisor`. Solo puede
proponer un `semantic_interpreter_candidate` validado; si falla, el sistema
vuelve a `rules_fallback`.

En Ubuntu nativo:

```bash
cd ~/TFG/TFG
cp .env.example .env
nano .env
```

Dentro de `.env`:

```bash
TFG_SEMANTIC_BACKEND=cloud
GEMINI_API_KEY=
VOICE_GATEWAY_SEMANTIC_INTERPRETER_TIMEOUT_SECONDS=3.0
VOICE_GATEWAY_SEMANTIC_INTERPRETER_CLOUD_MIN_INTERVAL_SECONDS=12.0
VOICE_GATEWAY_SEMANTIC_INTERPRETER_GEMINI_MODEL=gemini-3.1-flash-lite
VOICE_GATEWAY_SEMANTIC_INTERPRETER_GEMINI_MODELS=gemini-3.1-flash-lite,gemini-3.5-flash,gemini-2.5-flash-lite,gemini-2.5-flash
```

Pega la clave real solo en `.env` local, en la variable `GEMINI_API_KEY`. No pegues
la clave en `.env.example`, en documentacion ni en comandos que vayan a logs.
`.env` esta ignorado por Git y es el unico sitio previsto para el token API
local.

Para reservar Gemini a los casos que tampoco resuelva el modelo local, usa el
modelo promovido por la campana persistente. No fijes a mano un endpoint o un
GGUF candidato en `.env`:

```bash
./scripts/semantic_training_campaign.sh status
jq '{status,selected_model,runtime_activated}' \
  var/semantic/campaigns/hri-qwen3-1.7b-v6/release-controller.json
```

Solo una promocion aprobada escribe `var/semantic/local_model.env`, con Ollama en
`http://127.0.0.1:11434/api/chat`, formato `ollama_chat`, autostart y hashes de
la evidencia. El Centro de Control valida ese contrato antes de cargarlo y
precarga el modelo al arrancar, nunca durante una orden. Si el servicio local no
responde, vuelve a reglas y, si procede, a Gemini.

Con `TFG_SEMANTIC_BACKEND=cloud`, Gemini sigue siendo recuperacion `rules-first`:
solo se llama si las reglas locales dejan la frase en `unknown`, ambigua o con
baja confianza. El intervalo de 12 segundos protege cuotas bajas como 5 RPM; si
la recuperacion cloud no esta disponible, el robot vuelve a `rules_fallback` y
no ejecuta nada que no entienda.

Para comprobar la clave sin mover simulacion ni robot:

```bash
./scripts/smoke_semantic_gemini_live.sh --require-key
```

Si Google limita RPM/cuota o devuelve alta demanda, el sistema cae a
`rules_fallback` y sigue usable. Para una prueba estricta de respuesta cloud
real se puede usar `--require-cloud`, sabiendo que consume una peticion y puede
fallar si el proyecto esta limitado.

En uso normal, aunque el backend cloud este activado, las frases que el parser
local entiende bien no llaman a Gemini. La API queda reservada para recuperar
frases ambiguas o no entendidas; si no hay modelo online disponible, el robot
pide aclaracion en lugar de inventar una accion.

Solo se permite una recuperacion Gemini simultanea. Si llega otra frase mientras
la primera peticion sigue en curso, el proveedor informa
`cloud.request_in_flight=true` y responde con `rules_fallback` sin esperar ni
gastar otra peticion de la cuota.

Despues arrancar:

```bash
./scripts/tfg_control_center.sh
```

Si no hay internet, cuota o clave API, la demo sigue usando `rules`; parada,
estado, navegacion basica, Safety y ROS no dependen de Gemini.

## Estrategia de modelos 2026-05-21

El stack no debe fijarse a un unico nombre de modelo porque OpenAI, Google y otros proveedores estan cambiando rapido sus familias de audio.

Decision actual:

- demo grafica: `mock`, siempre reproducible;
- micro real local: `faster_whisper`;
- cloud HTTP opcional: OpenAI transcribe configurable con `VOICE_GATEWAY_OPENAI_TRANSCRIBE_MODEL`;
- streaming futuro: OpenAI Realtime o Gemini Live solo como proveedor de transcripcion o normalizacion validada, nunca como actuador directo;
- salida hacia robot: siempre pasa por `intent_parser`, `safety_supervisor` y `task_manager`.

Snapshot de modelos a vigilar segun disponibilidad de cuenta en mayo de 2026:

- OpenAI: modelos de transcripcion HTTP compatibles con la API, familias `gpt-realtime*`, familias `gpt-audio*`, `gpt-4o-mini-transcribe` y `gpt-4o-transcribe`.
- Gemini: Gemini Live de baja latencia, Gemini Flash Live y nuevas generaciones Flash/Live disponibles por cuenta.
- Local/offline: `faster-whisper` sigue siendo la ruta de contingencia mas controlable para demo y laboratorio.

Si se actualiza el proveedor, el cambio correcto es anadir un backend nuevo de ASR o normalizacion que devuelva texto o JSON validado. No se debe conectar un modelo realtime directamente a comandos de movimiento.

Referencias publicas a revisar antes de cambiar proveedor:

- OpenAI models: <https://platform.openai.com/docs/models>
- OpenAI speech-to-text: <https://platform.openai.com/docs/guides/speech-to-text>
- OpenAI realtime transcription: <https://platform.openai.com/docs/guides/realtime-transcription>
- Vertex AI/Gemini models: <https://docs.cloud.google.com/vertex-ai/generative-ai/docs/models>

## Recorrido visual recomendado

Antes de empezar:

1. Ejecuta `./scripts/run_voice_nav2_demo.sh --backend whisper --robot-profile go2_visual --scenario lab_semantic` en Ubuntu local.
2. Coloca en pantalla navegador, RViz2 y Gazebo.
3. Ten abierto `/api/action-contract` en otra pestana si quieres mostrar el contrato.

Secuencia recomendada:

1. Di "robot, estado" y verifica que se reconoce texto sin movimiento.
2. Di "robot, avanza medio metro", revisa la intencion y pulsa ejecutar; Gazebo debe mostrar movimiento por `/cmd_vel`.
3. Di "robot, ve a la zona de inspeccion", confirma; la base navega al punto semantico visible en Gazebo y RViz.
4. Di "robot, ve al punto 32"; explica que es destino conocido de mapa y que el smoke lo verifica como `checkpoint_32`.
5. Di "robot, busca el punto amarillo"; explica que es percepcion mock sustituible por OpenCV/ArUco/camara real y que el panel ya tiene estado de entorno vivo.
6. Di "robot, patrulla las zonas peligrosas", confirma; Nav2 ejecuta una secuencia con inspeccion, vertido, laberinto y zona segura.
7. Di "robot, inspecciona el vertido peligroso"; verifica que la base llega y la inspeccion sigue mock.
8. Di "robot, captura camara externa"; revisa el frame orbital mock que mantiene estable la interfaz de percepcion.
9. Di "robot, recoge muestra ArUco 23", confirma; la base se aproxima y el D1
   mock representa una cinematica visible de agarre. No demuestra fuerza ni
   contacto fisico real; el D1 sigue siendo una capacidad solo simulada y esta
   congelado en hardware.
10. Di "robot, aborta emergencia a zona segura" durante una patrulla para mostrar preempcion.
11. Pulsa `PARADA ROJA` para mostrar el canal de corte inmediato sin ruta posterior.
12. Di "robot para" para cerrar con una orden segura.

## Explicacion tecnica resumida

1. "Hoy no estoy usando el robot real; estoy validando la capa HRI conectada a una simulacion ROS con apariencia Go2 y Nav2 sobre una base diferencial oculta."
2. "La voz entra por navegador/FastAPI, se transcribe y se convierte en una accion de alto nivel."
3. "Antes de ejecutar, el sistema muestra el texto reconocido, la accion interpretada y la decision de seguridad."
4. "En simulacion, una orden clara y permitida se ejecuta sin un boton adicional; si falta informacion, el robot pregunta antes de actuar."
5. "Tras validar el candidato, el comando entra en ROS y el adaptador lo traduce a `/cmd_vel` o a `NavigateToPose` de Nav2."
6. "Cada orden deja trazas, metricas y reporte JSON para poder auditar lo que paso."
7. "El movimiento que se ve no es una animacion de la web: se ejecuta en Gazebo y se mide por odometria ROS."
8. "La camara orbital externa es la referencia visual primaria y la camara frontal Go2 solo es auxiliar/diagnostica; ambas son interfaces mock. El brazo visible usa mallas Z1 como aproximacion D1-T solo de simulacion y no se conectara al Go2 real."

Comprobacion del contrato y de la presentacion:

```bash
cd ~/TFG/TFG
./.venv/bin/python -m pytest -q \
  tests/test_go2_visual_simulation_profile.py \
  tests/test_gazebo_d1_visual_arm_contract.py
./scripts/smoke_tfg_control_center_graphical.sh
```

En la inspeccion manual deben verse la carcasa y cuatro patas Go2, el brazo
Z1/D1-T aproximado y ninguna rueda. Un objetivo Nav2 debe actualizar `/odom` y
TF sin presentar marcha de patas. El smoke grafico requiere una sesion Ubuntu
con `DISPLAY` utilizable.

## Limites que se mantienen claros

- No decir que el brazo D1-T ya se mueve en hardware: solo existe la
  aproximacion visual Z1 y la cinematica mock de simulacion; el hardware esta
  congelado.
- No decir que Nav2 ya gobierna el Go2 real.
- No decir que la apariencia Go2 valida dinamica cuadrupeda, estabilidad o
  colisiones de patas: Nav2 sigue sobre la base diferencial oculta.
- No decir que las mallas Z1 validan la cinematica o el CAD de D1-T.
- No decir que ArUco real ya cierra el lazo con el brazo.
- No decir que el modelo cloud es obligatorio.

La promesa realista es: el contrato HRI, la seguridad, la autoejecucion
acotada de simulacion y la conexion ROS/Nav2 se pueden validar con una
presentacion Go2. La confirmacion humana sigue siendo una barrera de hardware,
no un paso rutinario de la demo simulada. Esta migracion visual no acredita
hardware ni desbloquea movimiento real.

El cierre de feedback de 2026-07-21 deja como siguiente trabajo manual el
bloque `lab_stress`, T01-T10, seguido de las comprobaciones de reutilizacion y
recuperacion del plan de pruebas. Es una continuacion de regresion, no una
validacion final manual ni una validacion de robot real; el detalle unico se
mantiene en `TFG_SIMULACION_PLAN_PRUEBAS_MANUALES.md` y
`38_Cierre_feedback_manual_simulacion_2026-07-21.md`.

## Si Gazebo/RViz no se mueven

Diagnostico rapido:

```bash
cd ~/TFG/TFG
./scripts/smoke_voice_nav2_motion.sh
ros2 topic info /cmd_vel
ros2 topic echo --once /odom
ros2 topic echo --once /tfg/sim_demo/status
```

Interpretacion:

- si el panel reconoce voz pero `/tfg/sim_demo/status` no cambia, falla el puente HRI hacia ROS;
- si el estado cambia pero `/cmd_vel` no tiene suscriptores, Gazebo no tiene robot activo;
- si `/cmd_vel` tiene suscriptor pero `/odom` no cambia, falla el plugin de control del robot;
- si `/odom` cambia pero no lo ves, el problema esta en la camara/vista de Gazebo o en RViz, no en el backend.
