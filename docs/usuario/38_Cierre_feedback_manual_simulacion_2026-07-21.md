# Cierre del feedback manual de simulacion

Fecha: 2026-07-21

## Alcance

Este documento convierte las observaciones manuales U01-F15 en regresiones de
software. El alcance es `SIMULATION`. No habilita movimiento, vision ni brazo
del Go2 real. Registra el cierre de cambios y la continuacion de pruebas; no
completa la validacion manual pendiente ni acredita un robot fisico.

## Cierre de la migracion visual Go2

El perfil visual por defecto de la demo es `go2_visual`. Usa las mallas
oficiales Unitree Go2 vendorizadas, pero no sustituye la planta de movimiento:
Nav2, colisiones, odometria, laser y `diff_drive` siguen sobre la base
diferencial oculta y validada. Las ruedas dejan de verse; las patas Go2 son
enlaces dinamicos ligeros, sin colision ni gravedad, fijados a esa base y no
generan la locomocion. Por ello este cierre no valida dinamica cuadrupeda,
marcha ni estabilidad del Go2.

El brazo visible es una aproximacion con mallas oficiales Unitree Z1 para
representar D1-T solo en simulacion. No se ha confirmado un CAD o URDF publico
D1-T y no se afirma equivalencia geometrica. La escena no valida cinematica o
dinamica D1-T, fuerza, carga, contacto ni hardware real.

TurtleBot permanece disponible solo como fallback explicito:

```bash
# Perfil Go2 por defecto, indicado de forma explicita.
./scripts/run_voice_nav2_demo.sh --backend whisper --robot-profile go2_visual --scenario lab_semantic

# Fallback visual anterior.
./scripts/run_voice_nav2_demo.sh --backend whisper --robot-profile turtlebot_legacy --scenario lab_semantic
```

Ambos comandos son exclusivos de `SIMULATION`. El launcher fuerza a `0` los
flags de movimiento, navegacion y brazo reales; la migracion visual no desbloquea
movimiento fisico.

La correccion evita dos extremos:

- no se amplia el contrato con cientos de frases locales;
- tampoco se delega la ejecucion a un modelo generativo.

La cadena sigue siendo:

```text
ASR -> reglas -> modelo local `:latest` precargado -> Gemini excepcional
    -> parser cerrado -> grafo HRI -> SafetySupervisor -> TaskManager -> ROS
```

Los modelos solo proponen una reformulacion estructurada. ROS ejecuta y el
`action_state` observado decide lo que se puede afirmar por voz.

## Correcciones sistemicas

| Observacion manual | Correccion aplicada | Evidencia principal |
| --- | --- | --- |
| `ve a` llega como `vea`, `bea`, `v a` o `b a` | normalizacion ASR previa al parser, sin duplicar intents | `tests/test_speech_aid.py`, `tests/test_intent_parser.py` |
| foto, inspeccion y aproximacion se confundian | acciones y canonicalizaciones separadas; una foto dirigida conserva objetivo, clase y color | `tests/test_semantic_simulation_autoexecute_e2e.py` |
| F08-F10 no usaban el backend opcional | el gateway acepta candidatos cerrados validos aunque el dialogo determinista solo ofrezca menu o no encuentre el sinonimo | `scripts/smoke_semantic_local_model_live.sh` |
| el modelo podia parecer activo sin estar cargado | el launcher valida la promocion, precarga Ollama y publica readiness real antes del uso | `scripts/start_local_semantic_model.sh` |
| una aclaracion aparecia en UI pero no se oia | el Centro de Control envia respuestas, bloqueos y errores a Piper con deduplicado | `tests/test_control_action_panel.py` |
| `estado` devolvia una frase circular | el adaptador narra disponibilidad, movimiento y pose confirmada | `tests/test_turtlebot_sim_runtime_regressions.py` |
| salud e inventario podian quedar obsoletos entre ordenes | heartbeat SIM cada segundo desde la camara orbital; republica salud/inventario y declara frame no fresco sin fabricar detecciones | `tests/test_turtlebot_sim_runtime_regressions.py` |
| `explora el laboratorio` terminaba inmovil | una exploracion completa queda marcada como `presentation_tour` y, solo en simulacion, recorre objetivos navegables y narra llegadas | `tests/test_intent_parser.py`, `tests/test_turtlebot_sim_presentation_tour_contract.py` |
| patrulla o destino ausente dejaba trabajo colgado | catalogo filtrado por escenario y terminal bloqueante que limpia el workflow | `tests/test_turtlebot_sim_runtime_regressions.py` |
| marcadores o zonas inexistentes usaban coordenadas de otro mapa | resolucion limitada a estaciones y marcadores visibles del escenario activo | `tests/test_manual_simulation_feedback_regressions.py` |
| parser, simulador y pruebas podian divergir en las poses | `reference_catalog.py` pasa a ser la unica geometria canonica compartida | `tests/test_manual_feedback_cross_layer_contract.py` |
| checkpoints de suelo se trataban como obstaculos | `checkpoint_32`, `yellow_target`, marcadores y zonas son metas transitables; solo los volumenes fisicos bloquean | `tests/test_sim_visualization_contract.py` |
| YOLO podia confundirse con el inventario geometrico | el observador orbital ejecuta inferencia 2D real en un topic separado; el catalogo sigue siendo la autoridad geometrica SIM | `tests/test_manual_feedback_yolo_simulation_path.py` |
| parar podia responder que se cancelo la tarea de detenerse o liberar antes de tiempo | frases terminales especificas y correlacion con la terminal de la accion activa antes de liberar ordenes normales | `tests/test_phrasebook.py`, `tests/test_hri_response_planner.py`, `tests/test_voice_gateway_api.py` |
| abortar a zona segura solo detenia la base | preempcion, frenado, limpieza y recuperacion Nav2 mediante candidatos seguros; no se anuncia llegada sin terminal observada | `tests/test_turtlebot_sim_runtime_regressions.py`, `tests/test_voice_gateway_api.py` |
| empuje o boton se completaban a distancia | Nav2 aproxima, prueba poses alternativas y solo despues permite el tramo lento de contacto | `tests/test_turtlebot_sim_runtime_regressions.py` |
| repetir una interaccion podia bloquear la siguiente | toda terminal limpia goal, cola, animacion y estado de aproximacion | `tests/test_turtlebot_sim_runtime_regressions.py` |
| agarrar no tenia operacion inversa | `suelta`, `deja`, `posa` y `deposita` desacoplan el objeto simulado, abren la pinza y limpian el objeto retenido antes de aceptar otra tarea | `tests/test_intent_parser.py`, `tests/test_sim_visualization_contract.py`, `tests/test_turtlebot_sim_runtime_regressions.py` |
| una foto de objeto se confirmaba desde lejos | navegacion a pose de observacion y captura frontal tras llegada | `tests/test_turtlebot_sim_runtime_regressions.py` |
| boton y muestra eran poco legibles | boton orientado hacia el area navegable, embolo visible y muestra materializada en la estacion de recogida | `tests/test_sim_world_materialization.py` |
| `lab_obstacles` no era un recorrido util | pasillos separados, poses alcanzables y colisiones declaradas en SDF y mapa | `scripts/smoke_tfg_semantic_world.sh` |
| el brazo solo se veia como estado abstracto | el D1 simulado conserva marcadores y joints ROS y se materializa como geometria visual exclusiva de Gazebo/RViz | `tests/test_gazebo_d1_visual_arm_contract.py` |
| TurtleBot seguia dominando la presentacion | `go2_visual` pasa a ser el perfil por defecto; `turtlebot_legacy` queda como fallback explicito sin cambiar Nav2 ni colisiones | `tests/test_go2_visual_simulation_profile.py` |

## Politica de camaras

- La camara orbital mantiene inventario y contexto general.
- `mira alrededor` puede refrescar esa vista sin imponer movimiento del robot.
- `explora el laboratorio` es una demostracion navegada solo en simulacion.
- Una foto dirigida obliga a aproximarse y usa la camara frontal del robot.
- `inspect` observa y orienta; no crea una fotografia ni un contacto ficticio.
- Un barrido LiDAR fisico sigue siendo una operacion explicita, acotada y
  separada de una observacion orbital.

## Backend semantico operativo

El token Gemini se configura unicamente en la variable `GEMINI_API_KEY` del
`.env` privado e ignorado por Git. No se escribe su valor en documentacion ni
en archivos versionados. Para activar la recuperacion cloud, el mismo `.env`
incluye:

```bash
TFG_SEMANTIC_BACKEND=cloud
```

La promocion local valida se carga desde `var/semantic/local_model.env`. El
alias declarado en ese archivo queda precargado en Ollama antes de probar voz.
No se debe editar el contrato a mano para saltar el gate. El orden operativo
es reglas, recuperacion local y Gemini solo de
forma excepcional al final. Un timeout, `429`, falta de red o salida invalida
vuelve a reglas o aclaracion.

Comprobaciones vivas, sin mover ROS:

```bash
./scripts/smoke_semantic_local_model_live.sh
./scripts/smoke_semantic_gemini_live.sh --require-key
./scripts/smoke_tts_gateway.sh
```

## Continuacion manual pendiente

La siguiente ejecucion es una campana limpia: no arrastra los comentarios ni
aprobaciones de la revision anterior.

1. Reinicia el stack con `go2_visual` y `lab_basic`.
2. Recorre los siete mapas del
   `TFG_SIMULACION_PLAN_PRUEBAS_MANUALES.md`, incluido `lab_stress` T01-T10.
3. Ejecuta despues, en ese orden, las secciones transversales del mismo plan y
   repite solo los casos U/B/S/O/I/D/F que generen una incidencia nueva.
4. Conserva evidencia de voz, `action_state`, pose y resultado visible; un
   resultado de UI aislado no cierra el caso.

Reinicia el escenario antes de cada bloque largo.

Antes del guion HRI, valida el contrato y la escena:

```bash
cd ~/TFG/TFG
./.venv/bin/python -m pytest -q \
  tests/test_go2_visual_simulation_profile.py \
  tests/test_gazebo_d1_visual_arm_contract.py
./scripts/run_voice_nav2_demo.sh --backend whisper --robot-profile go2_visual --scenario lab_semantic
```

En Gazebo y RViz deben verse Go2, cuatro patas y el brazo Z1/D1-T aproximado,
sin ruedas visibles. Un objetivo Nav2 debe actualizar `/odom` y TF mediante la
base diferencial, sin fingir marcha cuadrupeda. Para el gate grafico
automatizado, desde una sesion Ubuntu con `DISPLAY` utilizable:

```bash
./scripts/smoke_tfg_control_center_graphical.sh
```

```text
robot, estado
robot, explora el laboratorio
robot para
robot, aborta a zona segura
vea la botella verde
acercate a la pelota naranja
empuja la pelota naranja
coge la botella verde
suelta la botella
inspecciona la caja azul
haz una foto de la botella verde
pulsa el boton rojo
inicia la ruta guiada de objetos
siguiente
cancela la demostracion
acorta la distancia con el balon naranja
aparta con un empuje suave el balon naranja
inmortaliza el recipiente esmeralda
```

Para aprobar, la voz, la fase ROS, la pose y la consecuencia visible deben
coincidir. Una respuesta textual sin consecuencia fisica no acredita empuje,
pulsacion, agarre, liberacion, foto dirigida ni navegacion.

## Frontera real

Nada de este cierre instala o habilita D1-T real. El brazo permanece
permanentemente desactivado en `HARDWARE_*`. Tampoco habilita locomocion del Go2:
el movimiento real continua bloqueado. La observacion orbital, la foto frontal
y cualquier eventual trabajo fisico requieren calibracion, TF, mapa, geofence,
parada fisica y validacion presencial separada; no forman parte de esta
migracion visual.
