# Centro de Control TFG

## Objetivo

El Centro de Control es la entrada recomendada para usar el TFG sin recordar
comandos sueltos:

```bash
cd ~/TFG/TFG
./scripts/tfg_control_center.sh
```

Abre una web local en:

```text
http://127.0.0.1:8010/control
```

La web no sustituye Gazebo, RViz2, Nav2, rqt ni las herramientas ROS nativas.
Las lanza y las supervisa como ventanas de Ubuntu ya configuradas.

El lanzador imprime un preflight no bloqueante de sesion grafica, puerto,
Docker, ROS2, RMW/CycloneDDS, GPU/OpenGL y audio. Por SSH puede mostrar
`WARN` en graficos aunque el Centro arranque correctamente.

Mientras el Centro esta vivo escribe:

```text
var/control_center/control_center.pid
```

Ese PID permite que los smokes, scripts de limpieza y diagnosticos distingan
entre una pagina antigua abierta en el navegador y una API real escuchando.

Para abrir Gazebo/RViz2/rqt desde la web, el Centro debe estar arrancado desde
la sesion grafica de Ubuntu. Si el icono `V2 00 Centro de Control` detecta una
instancia previa creada por SSH sin `DISPLAY` y esta en `IDLE`, la cierra y la
vuelve a levantar con la sesion grafica actual. Si hay una simulacion o robot
real activo, no la cierra automaticamente.

Los iconos V2 instalados por `scripts/install_v2_visualizacion_desktop.sh`
guardan la ruta del repo desde la que se generaron y no dependen del directorio
desde el que se pulse el icono. El wrapper comprueba esa ruta, prepara solo el
entorno grafico del usuario actual (`DISPLAY`, Wayland y runtime de GNOME) y
abre una terminal visible con cualquier error de arranque. `V2 00 Centro de
Control` solicita despues el arranque completo de simulacion con el escenario
de producto `lab_discovery`; el endpoint de simulacion fuerza
`TFG_TARGET_MODE=SIMULATION`, por lo que el icono no activa hardware real. Si
se mueve el checkout, vuelve a ejecutar el instalador desde la nueva ruta.

El Centro escucha exclusivamente en loopback (`127.0.0.1`, `localhost` o
`::1`). El launcher bloquea arranques concurrentes, reutiliza una instancia
saludable y, al cerrar, termina el grupo de procesos de Uvicorn para no dejar
workers residuales. Si un puerto local esta ocupado por un proceso ajeno, lo
informa y no lo mata.

Si la web muestra `NetworkError when attempting to fetch resource`, significa
que la pestana sigue abierta pero la API local se ha cerrado o ha sido parada
por un smoke. La solucion correcta es relanzar `V2 00 Centro de Control` o
ejecutar de nuevo `./scripts/tfg_control_center.sh`; la UI nueva muestra un
banner de desconexion y bloquea las acciones hasta reconectar.

## Modos

### Simulacion

Uso normal sin robot real.

Permite elegir escenario desde un selector dinamico. La UI reconstruye las
opciones con todos los escenarios registrados en `state.commands.scenarios`;
no depende de una lista HTML fija. Actualmente el registro contiene:

- `lab_basic`
- `lab_semantic`
- `lab_obstacles`
- `lab_interaction`
- `lab_discovery`
- `lab_office`
- `lab_stress`

`lab_discovery` es el escenario recomendado para uso diario, voz natural y
grabaciones del flujo sim-to-real: interior abierto con perimetro observable, robot
centrado en `x=0.0`, `y=0.0` y al menos siete objetos cercanos colocados por
semilla. La cantidad puede fijarse
para pruebas con `TFG_DISCOVERY_MIN_OBJECTS` y `TFG_DISCOVERY_MAX_OBJECTS`; el
generador conserva siempre las clases obligatorias para probar ambiguedad,
fragilidad y entidad humana: dos pelotas, botella, caja, boton, taza y persona.
`lab_semantic` queda como escenario tecnico estable para zonas, rutas guiadas y
regresion Nav2 con mapa conocido. `lab_obstacles` y `lab_stress` son los
escenarios correctos para demostrar costmaps, recovery, objetivo inalcanzable
y geofence bajo condiciones mas duras.
`lab_office` es la oficina interactiva: mobiliario, estaciones y objetos HRI
del catalogo estable, generados localmente para una demostracion navegable.

En `lab_discovery` el Centro consume el gate de cobertura real del gateway. El
escenario publica un inventario inicial inmediato; el Centro muestra inventario,
fase y objetos sin ordenar un giro. Si falta cobertura o validacion espacial,
ofrece una recuperacion explicita y vuelve a bloquear las acciones dependientes
del entorno hasta recuperar evidencia valida.

La referencia visual primaria es la camara orbital externa cuando tiene salud,
frescura, calibracion, TF y validacion espacial vigentes. La camara frontal del
Go2 es auxiliar y diagnostica. La recuperacion no gira 360 automaticamente: solo
se ofrece ante perdida de cobertura o evidencia invalida, y sigue siendo
fail-closed.

Permite elegir backend de voz:

- `whisper`: microfono local con ASR offline;
- `mock`: comandos escritos y smokes;
- `openai`: API externa si existe clave configurada.

En `Usar robot real`, la tarjeta `Reconocimiento del entorno` permite solicitar
explicitamente una recuperacion de cobertura y aceptar el inventario
presencialmente. `Aceptar inventario` permanece
deshabilitado hasta recibir inventario localizado y health de percepcion
`READY`. La aceptacion no sustituye a `SafetySupervisor`, geofence, costmaps ni
confirmaciones.

Al pulsar `Levantar todo`, el Centro llama al flujo estable de Gazebo, Go2 visual,
Nav2, RViz2, mocks ROS y gateway HRI. El brazo Z1 se muestra como proxy D1-T
exclusivamente simulado. TurtleBot3 solo se activa mediante su perfil fallback
explicito. El usuario ve estado simple, boton rojo,
ordenes sugeridas y acceso a la consola HRI completa.

El boton inicia el escenario seleccionado mediante el endpoint
`/api/control/start-simulation`; no declara readiness por si solo. La bienvenida
natural solo se emite una vez que el estado observado confirma runtime `ready`,
operacion `running`, modo `SIMULATION`, gateway saludable, ASR disponible e
interprete semantico listo y utilizable offline. Si falta cualquiera de esas
condiciones, el Centro mantiene el estado de arranque o bloqueo sin anunciar
que el laboratorio esta disponible.

El bloque `Siguiente mejor accion` actua como guia operativa contextual. No es
un plan estatico: consulta modo, estado del gateway, fase real de
`/tfg/hri/action_state`, inventario perceptivo y locks de la UI para proponer
el siguiente paso seguro. Ejemplos:

- en `IDLE` recomienda arrancar `lab_discovery` con voz local;
- durante `starting` o `stopping` pide esperar y bloquea acciones;
- durante `navigating` o `dwell` solo ofrece `estado`, `para` o `interrumpir`;
- en `lab_discovery` muestra el inventario inicial; solo propone exploracion si
  falta cobertura o validacion espacial;
- con inventario listo ofrece frases naturales como `robot, acercate a la
  pelota azul` o `robot, ensename la botella verde`.

Cuando el gateway HRI esta activo, la guia incorpora tambien frases del
cheatsheet `/api/lab-voice-cheatsheet`: en modo robot real seguro solo expone
frases `hardware_safe_now` como estado, foto o captura de camara; en simulacion
puede exponer frases marcadas como `simulation_only`. Las frases reconocidas
pero bloqueadas no se convierten en botones operativos. Si hay mas de seis
sugerencias, `estado` y `robot para` se mantienen visibles antes que acciones
de demostracion.

Cada tarjeta de esa guia muestra la etiqueta humana, la frase exacta que se va
a preparar/enviar, el modo de accion (`Preparar texto`, `Preguntar`,
`Previsualizar` o `Enviar ahora`) y, cuando viene del cheatsheet, el efecto o
motivo de seguridad de la frase. Asi el usuario no tiene que adivinar que
decirle al robot ni depender de tooltips ocultos.

Debajo de las acciones principales, la guia muestra tambien `Frases de
referencia` por modo. En simulacion incluye ejemplos de descubrimiento y dialogo
con objetos; en robot real seguro separa frases disponibles sin movimiento y
frases reconocidas pero bloqueadas. Al pulsar una frase disponible solo se carga
en la caja de texto para que el operador la revise; no se previsualiza ni se
ejecuta automaticamente.

Los botones de esa guia no publican ROS ni saltan el gateway. Las ordenes
normales entran por previsualizacion/confirmacion, y las ordenes prioritarias
usan el mismo camino reservado para seguridad (`estado`, `para`, `interrumpir`).

En simulacion, el Centro debe hacer visibles las interacciones `push_object`,
`press_button` y `grasp_object` mediante una aproximacion Nav2 a un punto de
standoff antes del gesto mock, el cambio observable del objeto, boton o efector
y su `action_state`. `take_snapshot` conserva el frame
de la camara orbital externa. Estas son evidencias de cinematica y estado
simulados, no de fuerza, contacto, friccion o manipulacion fisica. En hardware
las tres interacciones y el D1 permanecen bloqueados; el D1 es solo simulado y
esta congelado hasta superar sus gates presenciales.

El `standoff` no es unico: se ajusta a empujar, agarrar o pulsar y deja un tramo
final corto que debe verse antes del contacto simulado. Si Nav2 rechaza el lado
preferido, no encuentra ruta o agota el tiempo, el adaptador prueba accesos
laterales despejados. No se anuncia ni anima la interaccion desde lejos. Cuando
termina, el flujo libera objetivo, acercamiento y tarea pendiente para aceptar
la siguiente orden sin reiniciar la simulacion.

El gateway dispone ademas de `/api/semantic-interpret` para convertir texto
natural en un candidato semantico validado. Este candidato ayuda a evaluar la
comprension de frases abiertas, pero no ejecuta tareas: cualquier accion real
debe seguir pasando por el grafo HRI, confirmacion, `SafetySupervisor`,
`TaskManager` y estado ROS.

En el flujo conversacional, `/api/dialogue-turn` adjunta tambien ese bloque
`semantic_interpreter` junto al `semantic_frame` cerrado del grafo. Asi la UI y
las evidencias pueden mostrar que ha entendido la frase sin convertir el modelo
en autoridad de ejecucion.

El panel `Entendido como` muestra la frase canonica propuesta por
`reparse_hint.canonical_text`, el motivo del mapeo y la frontera de ejecucion.
Sirve para auditar por que una frase natural se ha conectado con una orden
conocida; no publica ROS ni habilita acciones fuera del parser cerrado, el
grafo, la confirmacion y la supervision de seguridad.

El interprete semantico normaliza frases naturales de laboratorio y conserva el
contexto de objeto sin ejecutar: por ejemplo `muestrame la taza roja de la
izquierda`, `ensename la mochila negra del fondo`, `acercate al cono amarillo
mas cercano` o `haz una foto de la caja azul a dos metros`. La salida sigue
siendo un candidato JSON validado, con frase canonica auditable y sin permiso
para publicar en ROS.

El bloque `Contrato backends` muestra que backends de interpretacion estan
admitidos (`rules`, `local_model`, `api_model`, `cloud_gemini`) y si el fallback
determinista es obligatorio. Aunque se active un modelo local o API, su salida
sigue siendo solo un candidato JSON validado.

La guia operativa tambien resume gates de cierre antes de la demo. `Release
offline` se marca como `ok` solo cuando el ultimo
`./scripts/validate_hri_offline_release.sh` termino en `PASS`; si falta, avisa,
y si hay fallos bloquea el cierre. `Go2 estatico` lee el ultimo readiness seguro
de `var/go2_lab_safe`: `WARN` con `0 fallos` es una advertencia revisable antes
de robot real, mientras que cualquier `fail>0` queda como bloqueo operativo.

La seleccion de escenario se aplica al siguiente arranque. Para cambiar de
`lab_discovery` a `lab_semantic`, `lab_obstacles`, `lab_interaction` u otro mapa, usa
`Parar runtime` o pulsa directamente `Lanzar simulacion` con
`force_stop_existing`: el backend ejecuta una parada transaccional antes de
arrancar el nuevo escenario. Durante `starting` o `stopping`, la UI y el API
bloquean nuevos arranques, apertura de herramientas y rosbag hasta que el
estado sea estable. Si queda un estado `emergency_stop`, la parada ya fue
aplicada: se puede usar `Parar runtime` o lanzar un nuevo modo con limpieza
transaccional. Esto evita dobles Gazebo/RViz2 o mezclar simulacion con robot
real.

La consola integrada permite:

- grabar audio por `push-to-talk`: mantener pulsado el boton, Espacio o Enter
  graba y soltar envia; perder el foco o cancelar descarta la captura;
- cortar la voz activa del robot al empezar a grabar una nueva orden (half-duplex);
- ver el texto reconocido antes de ejecutar;
- ver bajo la caja de texto si la frase es consulta, orden prioritaria, orden
  normal o una orden normal que debe esperar porque ROS esta ocupado;
- ver intencion, seguridad y candidato ROS;
- ver accion actual, fase real, destino y siguientes opciones;
- ver la actividad HRI reciente con fases y mensajes del runtime;
- una cola de ordenes server-side (`/api/hri/queue`): mientras hay una accion
  larga en curso, una orden normal nueva se rechaza con `409 runtime_busy` para
  no pisar la navegacion, mientras que `estado`, `para` y `emergencia` pasan
  siempre; la orden rechazada se reoferta cuando el runtime queda libre; el
  panel muestra si el runtime sigue ocupado, si hay reofertas listas y que
  `Revisar` solo carga/previsualiza la frase antes de exigir una nueva
  confirmacion humana;
- chips clicables de siguientes acciones: cargan la frase sugerida en la caja de
  texto para previsualizarla y confirmarla; la narracion usa frases cerradas
  (`robot, estado`, `robot, vuelve a la zona segura`, etc.) en vez de ids
  internos como `retry_safe`;
- confirmar o descartar por voz: `si`/`vale`/`dale` confirma el candidato,
  `no`/`cancela` lo descarta y `repite` recupera la ultima orden como candidato
  confirmable, sin ejecutarla directamente; las frases con parada (`no para`,
  `no te muevas`, `no sigas`, `interrumpe la orden`) tienen prioridad sobre la
  cancelacion de candidato;
- ver, en modo robot real seguro, frases que el HRI reconoce pero mantiene
  bloqueadas con su motivo; aparecen como avisos no operativos y no como
  botones ejecutables;
- escuchar y leer la respuesta del robot (Piper local; si Piper no da audio se
  muestra texto, sin voz del navegador);
- confirmar explicitamente la ejecucion.

Cuando el runtime termina de arrancar, el Centro pronuncia una unica
bienvenida contextual mediante Piper, por ejemplo: `Sistema preparado. Que te
apetece hacer hoy?`. La previsualizacion de una orden no habla. La voz se usa
al aceptar la ejecucion, solo al recibir un resultado ROS terminal desde
`action_state.phase=completed` (o el terminal correspondiente), al llegar a una
parada interactiva o al explicar un bloqueo.

En `lab_semantic` aparecen dos recorridos guiados principales:

- `inicia la ruta guiada de objetos`;
- `haz la demo guiada de capacidades`.

Cada recorrido navega mediante Nav2, se detiene en cada objetivo y publica
`phase=awaiting_choice`. En ese estado la UI muestra las opciones exactas del
objeto o zona y permite ejecutar una, pedir estado, detenerse o continuar con
`siguiente objetivo`. En esa pausa tambien se aceptan respuestas cortas
contextuales como `continua`, `sigue`, `siguiente` o `vamos`; fuera de una ruta
guiada no se convierten en navegacion. Una foto, inspeccion o interaccion mock
no destruye la ruta activa.

En simulacion, lo que hace seguro el movimiento es la cadena fail-closed
`/cmd_vel -> nav2_collision_monitor -> /cmd_vel_safe`: el robot solo escucha
`/cmd_vel_safe`, de modo que sin el monitor no se mueve, y un filtro keepout de
costmap replica el geofence dentro de Nav2 (un objetivo fuera del area segura lo
rechaza Nav2 aunque se salte la capa HRI).

Flujo basico para usuario no tecnico:

1. clic en el microfono y habla (o escribe la orden);
2. mira el texto reconocido, la intencion y la seguridad;
3. confirma diciendo `si` o pulsando confirmar (descarta con `no`);
4. observa la accion actual y su fase real (`accepted -> navigating -> completed`);
5. usa los chips para encadenar la siguiente accion, o di `repite` para volver a
   preparar la ultima orden sin ejecutarla;
6. ante cualquier duda, di `para`, `no te muevas`, `interrumpe la orden` o pulsa
   la parada roja.

Los comandos sugeridos no ejecutan directamente acciones normales: primero se
previsualizan y solo pasan al runtime tras pulsar `Ejecutar orden confirmada`.
La parada y el aborto siguen siendo acciones prioritarias.

La fuente principal de estado de accion es el topico ROS:

```text
/tfg/hri/action_state   std_msgs/msg/String con JSON tfg.hri.action_state.v1
```

El gateway escucha ese topico con QoS compatible con el adaptador y, como
respaldo, tambien acepta el `action_state` publicado dentro de
`/tfg/sim_demo/status`. La UI debe ver las mismas fases aunque el navegador o el
gateway se conecten despues de que el adaptador ya haya publicado el primer
estado.

Cuando conviven el snapshot periodico del API y eventos SSE de
`/api/runtime/events`, la UI escoge el `action_state.updated_at` mas reciente
para bloquear o habilitar botones. Esto evita que un evento `navigating`,
`blocked`, `completed` o `emergency_stopped` se vea pisado temporalmente por un
snapshot antiguo.

La orden que llega al adaptador de simulacion por `/hri/high_level_command` ya
ha pasado por `SafetySupervisor` y `TaskManager`. Es un comando ejecutable
post-seguridad; por eso el adaptador puede iniciar Nav2/Gazebo al recibirlo. El
resultado `/hri/execution_result` se mantiene como telemetria y diagnostico para
auditar aceptacion, confirmaciones y bloqueos.

El adaptador de simulacion publica fases como `accepted`, `dispatching`,
`navigating`, `dwell`, `awaiting_choice`, `completed`, `failed`, `blocked`,
`preempting`, `canceled` y `emergency_stopped`. El gateway las expone en:

```text
GET /api/runtime/action-state
GET /api/runtime/events
GET /api/runtime/events-snapshot
```

El Centro usa esos eventos para no anunciar una accion como terminada antes de
que Nav2/HRI la cierre realmente. Durante `navigating` o `dwell`, las ordenes
normales quedan bloqueadas; siguen permitidas ordenes de prioridad como
`estado`, `stop`, `interrumpe` o `aborta emergencia a zona segura`.
El gateway adjunta a cada evento una `spoken_response` publica construida con
la accion y fase reales. El mensaje diagnostico original se conserva para
auditoria, pero la voz usa nombres cotidianos, explica el progreso o bloqueo y
ofrece un siguiente paso. Solo `phase=completed` permite decir que la tarea ha
terminado.
El endpoint `events-snapshot` se reserva para smokes, auditoria y paquetes de
evidencia, porque permite leer el buffer de eventos sin mantener abierto un
stream SSE.

La respuesta hablada automatica del Centro usa Piper local. Si Piper no genera
audio, la respuesta se queda como texto visible y no se activa `speechSynthesis`
del navegador, para evitar voces duplicadas o acentos incorrectos.

El bloque `Progreso del runtime` muestra el mensaje de bloqueo actual y los
eventos recientes del supervisor. Cuando diga `Runtime estable`, se puede abrir
herramientas nativas, grabar rosbag o cambiar de modo usando la propia web.

### Robot real seguro

Uso presencial en laboratorio.

El modo inicial es `HARDWARE_SAFE_LAB`:

- preflight Ethernet/WiFi;
- CycloneDDS;
- deteccion de topics Go2;
- camara;
- rosbag;
- panel de voz;
- parada;
- sin movimiento real habilitado por defecto.

Los micro-movimientos y navegacion real quedan preparados como modos separados,
pero no se activan desde el arranque seguro.

El bloque `Fase real habilitada` permite armar de forma explicita:

- `HARDWARE_SAFE_LAB`: solo lectura, camaras, topics, rosbag y parada;
- `HARDWARE_MICRO_LAB`: micro-movimientos cortos con confirmacion presencial;
- `HARDWARE_MAPPED_LAB`: navegacion real solo con mapa validado;
- `HARDWARE_FULL_LAB`: modo futuro completo con habilitacion adicional.

El D1 no forma parte de ninguna fase hardware actual: sus estados de brazo y
agarre se ofrecen solo en `SIMULATION` como cinematica mock. En hardware queda
congelado y bloqueado hasta instalacion, calibracion, validacion de MoveIt/TF y
gates de seguridad especificos.

El Centro rechaza `MICRO`, `MAPPED` o `FULL` si faltan las confirmaciones
necesarias. Esta configuracion no elimina las barreras del runtime: solo deja
claro que el operador esta armando la fase correspondiente.

Si hay una simulacion activa y se inicia robot real seguro, el Centro ejecuta
teardown transaccional: intenta parada logica, cierra Gazebo/RViz2/Nav2/gateway
y limpia Docker/ROS antes de configurar el perfil de laboratorio. La transicion
inversa tambien pasa por limpieza; no se mezclan dominios ni procesos.

Al arrancar, el Centro reconcilia `state.json`: si ve un modo antiguo marcado
como activo pero no hay procesos, herramientas ni gateway vivos, vuelve a
`IDLE`. Esto evita bloqueos tras cierres bruscos, reinicios o pruebas antiguas.

### Panel tecnico

Zona para desarrollo y auditoria:

- doctors;
- smokes;
- preview offline de `lab_discovery` (`scripts/render_lab_discovery_map_preview.sh`)
  para revisar el mapa aleatorio, objetos y goals sin abrir Gazebo;
- configuracion runtime (`ROS_DOMAIN_ID`, `RMW_IMPLEMENTATION`,
  `ROS_LOCALHOST_ONLY`, `TFG_TARGET_MODE`, escenario/backend por defecto e
  interfaz Go2);
- procesos vivos;
- logs;
- estado Docker/ROS;
- diagnostico bajo demanda de Git, Docker, ROS graph y variables clave;
- contratos HRI y robot desde endpoints cerrados:
  - `/api/action-contract`,
  - `/api/runtime-contract`,
  - `/api/go2-real-adapter-contract`,
  - `/api/hri-contract-audit`;
- `rosbag2` con presets cerrados (`simulation_core`, `go2_observability`,
  `all`) y parada supervisada;
- apertura de RViz2, Gazebo y rqt;
- cierre de herramientas nativas abiertas desde el Centro;
- exportacion de evidencias.

Los botones tecnicos no ejecutan shell libre. Cada accion esta allowlistada.

## Parada roja

El boton `PARADA ROJA` llama al endpoint del Centro y este ejecuta la parada de
emergencia logica disponible en el stack. En simulacion publica `Twist` cero y
llama al gateway HRI si esta activo.

En robot real, la parada software no sustituye el mando/vendor stop fisico. Es
una capa adicional para cortar el flujo HRI y dejar evidencia.

## Evidencias

El boton `Generar evidencia` crea:

```text
var/control_center/evidence/<timestamp>/
```

Incluye:

- `control_state.json`: modo, escenario, gateway y runtime;
- `events.json`: eventos recientes del supervisor;
- `selected_tests.json`: doctors, smokes y previews tecnicos ejecutados desde el paquete;
- `diagnostics.json`: Git, Docker, ROS y entorno, si se pidio diagnostico;
- `contracts.json`: contratos HRI vivos, si el gateway responde;
- `visual_capture.json`: sesion grafica, estado de UI, intentos de captura y
  resultado;
- `ui_static/`: copia local de `control.html`, `control.css`, `control.js` y
  favicon para revisar la interfaz usada aunque el servidor ya no este vivo;
- `screenshots/`: capturas PNG si la sesion grafica permite usar
  `gnome-screenshot`, `grim`, `scrot` o `import`;
- `SUMMARY.md`: resumen para entrega o sesion tecnica.

La captura de ventanas nativas es best-effort y usa solo comandos cerrados.
SSH o GNOME/Wayland pueden bloquear capturas remotas; en ese caso el paquete
sigue siendo valido porque conserva snapshot de UI, contratos, estado, logs,
rosbag y salidas de validacion.

Desde el panel tecnico se pueden marcar doctors, smokes y el preview offline de
`lab_discovery` para incluirlos en el paquete de evidencia. El Centro ejecuta
solo los tests seleccionados y guarda tambien `diagnostics.json` con Git, Docker,
ROS y entorno. Cuando se ejecuta `preview_lab_discovery_map`, el resultado del
test incluye los artefactos `map_preview.svg` y `map_preview.json` bajo
`var/control_center/evidence/lab_discovery_map/`, de forma que la UI y el paquete
pueden enlazar el mapa aleatorio generado sin lanzar Gazebo.

Los JSON/Markdown exportados por el Centro redaccionan patrones habituales de
secretos (`*_API_KEY`, `TOKEN`, `PASSWORD`, claves OpenAI/Gemini/GitHub y URIs
con credenciales). Los logs brutos bajo `var/` siguen siendo artefactos locales
de diagnostico: para compartir evidencias se debe usar el paquete exportado, no
comprimir manualmente carpetas de logs.

El smoke oficial del Centro es:

```bash
./scripts/smoke_tfg_control_center.sh
```

Valida health/UI, diagnostico, fases reales, exportacion de evidencia,
contratos HRI iniciales, configuracion runtime, arranque de simulacion
`lab_basic` en backend `mock`, contratos HRI vivos tras arrancar el gateway,
grabacion `rosbag2` corta, parada por API y limpieza de procesos
Gazebo/RViz/Nav2/control-center. Tambien comprueba que la UI expone
`Progreso del runtime` y que `state` incluye `ui_locks`.

El smoke grafico del Centro es:

```bash
./scripts/smoke_tfg_control_center_graphical.sh
```

El smoke de ciclo de vida HRI es:

```bash
./scripts/smoke_hri_action_lifecycle.sh
```

Requiere que la simulacion este arrancada. Envia una orden al gateway, observa
`/api/runtime/action-state` y valida que se vea una fase de envio/navegacion,
una fase terminal `completed`, liberacion de nuevas ordenes y siguientes
acciones sugeridas.

Este smoke debe ejecutarse desde la sesion grafica Ubuntu, no por SSH. Arranca
el Centro en un puerto temporal, lanza simulacion con visualizadores, comprueba
que `gzclient` y `rviz2` aparecen como procesos nativos y despues limpia el
runtime. Tambien esta disponible desde el panel tecnico como `Smoke grafico
Centro`.

Evidencia ya observada en GNOME para la IP de casa:

```text
DISPLAY=:0 WAYLAND_DISPLAY=wayland-0
Visualizadores nativos detectados
PASS smoke_tfg_control_center_graphical
```

Esto valida la decision arquitectonica: Gazebo y RViz2 se lanzan como ventanas
nativas desde el Centro; no estan embebidos en el navegador.

## Uso recomendado

1. Ejecutar `./scripts/tfg_control_center.sh`.
2. Entrar en `Usar simulador`.
3. Mantener `lab_discovery` salvo que quieras una regresion tecnica concreta.
4. Pulsar `Lanzar simulacion`.
5. Esperar estado `ready`.
6. Ejecutar `robot, explora el laboratorio` solo si la guia informa falta de
   cobertura o validacion espacial.
7. Usar inventario, comandos sugeridos o escribir ordenes naturales sobre los
   objetos detectados.
8. Abrir RViz2/Gazebo desde la propia web si no se abrieron.
9. Usar `PARADA ROJA` o `Parar runtime` para cerrar.
10. Para cambiar de escenario o pasar a robot real, usar la propia web; no hace
   falta cerrar procesos manualmente.

Mientras el runtime no este estable:

- `Lanzar simulacion` queda bloqueado;
- `Usar robot real` queda bloqueado;
- los visualizadores nativos quedan bloqueados;
- `rosbag2` queda bloqueado;
- los comandos HRI quedan bloqueados si el gateway esta parado.

Si algo queda incoherente, primero pulsa `Parar runtime`. Si la pagina indica
desconexion, relanza el icono `V2 00 Centro de Control`.

Para laboratorio:

1. Entrar en `Usar robot real`.
2. Confirmar interfaz de red.
3. Mantener preflight activado.
4. Iniciar `Go2 seguro`.
5. Validar camara/topics/rosbag antes de cualquier fase de movimiento.

## Interfaz renovada (2026-07-18)

- Tres vistas conservan todas las funciones: simulador, robot real y panel
  tecnico. Los detalles de IA, inventario, grafo, identificadores y herramientas
  se abren solo cuando hacen falta.
- El modo simulacion, el robot real y el panel tecnico tienen acentos propios.
  En simulacion, voz, progreso, siguiente accion y cola se distinguen por color,
  texto y borde; ningun estado depende solo del color.
- Los arranques de simulacion y Go2 muestran `loading`, exito, advertencia o
  error junto al control que los origina, con anuncios accesibles y botones
  bloqueados claramente diferenciados.
- Microfono `push-to-talk`: mantener pulsado graba y soltar envia. Al iniciar
  una captura se corta primero la voz activa del robot para mantener half-duplex.
- El lanzador de escritorio "V2 00 Centro de Control" abre esta interfaz;
  "V2 01 Abrir panel voz" abre la consola HRI avanzada (cola de ordenes
  global, tarjeta de accion en vivo y chips de siguientes acciones).
