# Guia de grabacion de la simulacion HRI

Estado: guia operativa para generar videos de la parte simulada.

Esta guia sirve para grabar la entrega de la simulacion usando el Centro de
Control, Gazebo, RViz2, Nav2, rosbag2 y la consola HRI. El objetivo del video
es mostrar que el sistema no es una demo visual aislada: las ordenes pasan por
API, grafo HRI, seguridad, TaskManager y runtime ROS antes de producir cambios
visibles en los visualizadores nativos.

## Preparacion

En Ubuntu nativo:

```bash
cd ~/TFG/TFG
./scripts/tfg_control_center.sh
```

Abrir:

```text
http://127.0.0.1:8010/control
```

Antes de grabar:

1. Cerrar simulaciones antiguas con `Parar runtime`.
2. Elegir `Usar simulador`.
3. Seleccionar escenario.
4. Seleccionar backend de voz:
   - `Whisper local` si se va a usar microfono.
   - `Mock texto` si se quiere grabar sin riesgo de ruido.
5. Mantener activado `Abrir Gazebo y RViz2`.
6. Pulsar `Lanzar simulacion`.
7. Esperar a que `Progreso del runtime` indique runtime estable.
8. Abrir o enfocar Gazebo, RViz2 y la consola web.
9. Iniciar grabacion de pantalla.

Durante la grabacion no se lanzan comandos desde terminal. La demostracion debe
salir desde el Centro de Control y los visualizadores nativos.

## Narracion base

Texto breve para empezar el video:

```text
Esta simulacion muestra la capa HRI del TFG funcionando como asistente general
de laboratorio. La entrada principal es el Centro de Control. Desde aqui se
lanzan Gazebo, RViz2, Nav2, el gateway de voz, los mocks de camara y brazo, los
smokes y rosbag2. La web no reimplementa ROS: controla y supervisa las
herramientas nativas.

El usuario habla o escribe una orden. La orden se transcribe, pasa por el
DialogueManager y el supergrafo HRI, se convierte en una accion cerrada del
contrato, se valida con SafetySupervisor y solo entonces TaskManager la envia
al runtime simulado. Si la accion no encaja con el objeto, el perfil o la
seguridad, el robot responde explicando el bloqueo y propone alternativas.
```

## Capas que se deben mostrar

| Capa | Que se ve en pantalla | Que se narra |
|---|---|---|
| Centro de Control | modo, escenario, backend, boton rojo, consola HRI | punto unico de entrada |
| Gateway HRI | transcripcion, intencion, seguridad, candidato | voz/texto se transforma en comando estructurado |
| DialogueManager | respuesta hablada, opciones siguientes | grafo cerrado, no LLM controlador |
| SafetySupervisor | permitido/bloqueado, confirmacion | reglas de seguridad y perfiles |
| TaskManager | accion ejecutada, resultado | orquestacion y preempcion |
| Gazebo | robot y mundo simulado | movimiento fisico simulado |
| RViz2 | mapa, TF, robot, plan, etiquetas, costmaps | observabilidad ROS |
| rosbag2 | grabacion de topics | evidencia reproducible |

## Escenarios del Centro de Control

| Escenario | Uso recomendado | Visualizadores |
|---|---|---|
| `Basico` (`lab_basic`) | arranque rapido, comandos simples, parada | Gazebo/RViz basico |
| `Semantico` (`lab_semantic`) | escenario principal de entrega | zonas, objetos, etiquetas y rutas |
| `Obstaculos` (`lab_obstacles`) | seguridad, pasillos, costmaps y recuperacion | rutas bloqueadas y obstaculos |
| `Interaccion` (`lab_interaction`) | objetos portables: pelota, botella, caja, cono | affordances por objeto |
| `Stress` (`lab_stress`) | abortos, saturacion, bloqueo y rosbag | preempcion y fallos controlados |

## Video 1. Centro de Control y escenario basico

Objetivo: demostrar que el sistema arranca desde una sola interfaz.

Pasos:

1. Abrir `Usar simulador`.
2. Seleccionar `Basico`.
3. Pulsar `Lanzar simulacion`.
4. Mostrar que Gazebo y RViz2 se abren como ventanas nativas.
5. En la consola HRI escribir o decir: `que puedes hacer`.
6. Mostrar la respuesta del robot y las opciones sugeridas.
7. Decir: `robot, estado`.
8. Decir: `robot para`.

Narracion:

```text
En este primer bloque muestro el flujo base. El Centro arranca la simulacion,
abre Gazebo y RViz2, levanta el gateway HRI y deja el sistema listo sin usar
terminal. La primera orden no mueve el robot: pregunta capacidades. La segunda
lee estado. La tercera ejecuta parada, que esta siempre disponible.
```

Comandos utiles:

| Voz/texto | Resultado esperado |
|---|---|
| `que puedes hacer` | respuesta de capacidades y sugerencias |
| `recomiendame una tarea` | sugerencia dependiente del perfil |
| `robot, estado` | lectura de estado runtime |
| `diagnostico` | lectura equivalente de estado |
| `robot para` | parada logica inmediata |
| `stop` | parada logica inmediata |

## Video 2. Escenario semantico principal

Objetivo: mostrar mapa semantico, zonas conocidas y navegacion Nav2.

Pasos:

1. Parar runtime si hay otro escenario activo.
2. Seleccionar `Semantico`.
3. Lanzar simulacion.
4. Mostrar Gazebo desde arriba.
5. Mostrar RViz2 con mapa, etiquetas, robot, TF y rutas.
6. Decir: `robot, ve a la zona de inspeccion`.
7. Confirmar cuando la UI lo pida.
8. Mostrar plan y movimiento en RViz/Gazebo.
9. Decir: `robot, ve a la zona de carga`.
10. Confirmar.
11. Decir: `robot, ve a la zona segura`.

Narracion:

```text
Este escenario muestra el mapa principal. Las zonas no son texto decorativo:
son destinos semanticos que se convierten en acciones Nav2. La orden de voz
entra como lenguaje natural, se transforma en `go_to_pose` o
`go_to_charging_station`, exige confirmacion y despues se ejecuta sobre Nav2.
En RViz se ve el robot, el mapa, los planes y las etiquetas; en Gazebo se ve
el movimiento simulado.
```

Comandos por zona:

| Voz/texto | Accion | Resultado |
|---|---|---|
| `robot, ve a la zona de inspeccion` | `go_to_pose` | navegacion a zona de inspeccion |
| `robot, ve a la zona de carga` | `go_to_charging_station` | navegacion a estacion de carga |
| `recarga bateria` | `go_to_charging_station` | destino de carga |
| `robot, ve a la zona segura` | `go_to_pose` / `return_home` | retorno a zona segura |
| `vuelve al origen` | `return_home` | retorno a home |
| `navega a x 1 y 2` | `go_to_pose` | destino por coordenadas |

## Video 3. Movimiento directo y limites

Objetivo: demostrar que los movimientos manuales estan acotados.

Pasos:

1. Mantener `Semantico` o `Basico`.
2. Decir: `robot, avanza medio metro`.
3. Mostrar odometria/movimiento corto.
4. Decir: `gira izquierda 45 grados`.
5. Decir: `robot, retrocede medio metro`.
6. Decir: `robot para`.

Narracion:

```text
Estos comandos no son navegacion por mapa, son movimiento directo. Aun asi no
se publica velocidad libre: el parser extrae distancia o angulo, seguridad
limita el valor y el runtime simulado lo cierra por odometria. Esta misma
familia de acciones sera la base de micro-movimientos reales, pero en hardware
queda bloqueada hasta activar el perfil fisico correspondiente.
```

Comandos de movimiento:

| Voz/texto | Accion | Seguridad |
|---|---|---|
| `robot, avanza medio metro` | `move_forward` | distancia acotada |
| `avanza 1 metro` | `move_forward` | distancia acotada |
| `robot, avanza 20 centimetros` | `move_forward` | micro-movimiento reconocido |
| `robot, retrocede medio metro` | `move_backward` | distancia acotada |
| `atras 1 metro` | `move_backward` | distancia acotada |
| `gira izquierda 45 grados` | `turn_left` | giro acotado |
| `gira derecha 45 grados` | `turn_right` | giro acotado |
| `robot para` | `stop` | siempre permitido |

## Video 4. Objetos y affordances

Objetivo: mostrar que el robot adapta acciones al tipo de objeto.

Usar escenario `Interaccion` o `Semantico`.

### Pelota

Comandos:

| Voz/texto | Resultado esperado |
|---|---|
| `robot, busca la pelota naranja` | detecta clase `ball` y ofrece acciones |
| `empujala` | candidato de empuje suave si zona despejada |
| `confirmo` | prepara ejecucion del candidato |

Narracion:

```text
La pelota es un objeto de bajo riesgo si el area esta despejada. El grafo HRI
permite foto, inspeccion, aproximacion y empuje suave. El empuje no es una
accion libre: requiere confirmacion y sigue pasando por seguridad.
```

### Botella

Comandos:

| Voz/texto | Resultado esperado |
|---|---|
| `robot, busca la botella verde` | detecta clase `bottle` |
| `empujala` | bloqueo por fragilidad/derrame |
| `que alternativas seguras tengo` | foto, inspeccion o sujecion futura D1 |

Narracion:

```text
La botella demuestra sentido comun operativo. Aunque el usuario pida empujar,
el sistema lo bloquea porque una botella puede romperse, caer o derramar
liquido. La respuesta no se limita a decir no: ofrece alternativas seguras.
```

### Cubo blando

| Voz/texto | Resultado esperado |
|---|---|
| `robot, busca el cubo blando` | clase `soft_object` |
| `empujalo` | candidato de empuje suave |

### Cono

| Voz/texto | Resultado esperado |
|---|---|
| `robot, inspecciona el cono naranja` | inspeccion/foto/referencia visual |
| `robot, empuja el cono` | bloqueo: el cono delimita zona, no se empuja |

### Caja

| Voz/texto | Resultado esperado |
|---|---|
| `robot, recoge la caja azul` | bloqueo: peso/contenido desconocido |
| `robot, inspecciona la caja azul` | snapshot o inspeccion sin contacto |

### Vaso/taza

| Voz/texto | Resultado esperado |
|---|---|
| `robot, empuja el vaso rojo` | bloqueo por fragilidad/derrame |
| `robot, inspecciona el vaso rojo` | inspeccion sin contacto |

### Herramienta

| Voz/texto | Resultado esperado |
|---|---|
| `robot, coge el destornillador` | bloqueo hasta D1/MoveIt validado |
| `robot, inspecciona la herramienta` | inspeccion sin contacto |

### Objeto desconocido

| Voz/texto | Resultado esperado |
|---|---|
| `robot, empuja el objeto raro` | bloqueo por baja clasificacion |
| `no sabes que objeto es` | pedir etiqueta/foto/aclaracion |

## Video 5. Marcadores, vision y diferencia entre mapa y percepcion

Objetivo: explicar que no es lo mismo ir a un destino conocido que buscar algo.

Usar escenario `Semantico` o `Interaccion`.

Comandos:

| Voz/texto | Tipo | Resultado |
|---|---|---|
| `robot, inspecciona el marcador 23` | marcador conocido | inspeccion asociada a ArUco |
| `acercate al marcador aruco 23` | marcador -> destino | aproximacion mock/semantica |
| `robot, toca el marcador 23` | contacto | bloqueo hasta D1 real |
| `busca el punto amarillo` | percepcion mock | busqueda visual simulada |
| `ve al objeto amarillo` | percepcion mock | objetivo visual simulado |
| `no veo el marcador` | contingencia | no usa el marcador como objetivo fisico |

Narracion:

```text
Aqui distingo dos familias. `Ve al punto 32` o `inspecciona el marcador 23`
usan referencias conocidas. `Busca el punto amarillo` es una tarea perceptiva:
en simulacion se modela como mock sustituible; en robot real dependera de
camara calibrada, ArUco/OpenCV o el modulo de vision avanzado.
```

## Video 6. Brazo D1 mock y manipulacion

Objetivo: mostrar la frontera entre contrato HRI y brazo real pendiente.

Comandos:

| Voz/texto | Accion | Resultado |
|---|---|---|
| `prepara brazo` | `arm_ready` | D1 mock visible/estado articulaciones |
| `recoge brazo` | `arm_stow` | postura recogida mock |
| `abre pinza` | `gripper_open` | pinza mock abierta |
| `cierra pinza` | `gripper_close` | pinza mock cerrada |
| `recoge la muestra del marcador aruco 23` | `pick_marker_object` | pick mock con confirmacion |

Narracion:

```text
Las acciones de brazo existen como contrato HRI y mock ROS. Esto permite
probar dialogo, confirmacion, seguridad y visualizacion sin afirmar que el D1
real ya este integrado. En hardware, estas acciones pasan a `HARDWARE_ARM_LAB`
y requieren contrato D1/MoveIt, limites articulares y parada real validada.
```

## Video 7. Obstaculos, bloqueos y recuperacion

Objetivo: mostrar que la seguridad no depende de que el usuario elija bien.

Usar escenario `Obstaculos` o `Stress`.

Comandos:

| Voz/texto | Resultado esperado |
|---|---|
| `robot, inspecciona el obstaculo` | snapshot/inspeccion sin empujar |
| `hay una persona en medio` | bloqueo por zona ocupada |
| `la botella se ha caido` | bloqueo de movimiento/contacto |
| `hay liquido en la ruta` | zona no cruzable |
| `objeto fuera de alcance` | no fuerza aproximacion |
| `demasiado cerca` | emergencia/bloqueo de seguridad |
| `reinicia conversacion` | vuelve a estado seguro de dialogo |

Narracion:

```text
Estos casos muestran contratiempos. El usuario no tiene que conocer ROS ni
seguridad robotica: puede decir que hay liquido, una persona, un objeto caido o
que el robot esta demasiado cerca. El grafo traduce eso a un bloqueo seguro,
mantiene stop disponible y exige reset o nueva orden clara antes de continuar.
```

## Video 8. Rutas compuestas, patrulla, exploracion y parada

Objetivo: mostrar tareas de alto nivel y preempcion.

Usar `Semantico` o `Stress`.

Comandos:

| Voz/texto | Accion | Resultado |
|---|---|---|
| `patrulla la ruta de inspeccion` | `patrol_route` | secuencia Nav2 |
| `haz una ronda de seguridad` | `patrol_route` | secuencia equivalente |
| `patrulla las zonas peligrosas` | `patrol_hazardous_zones` | ruta por zonas de riesgo |
| `haz ronda de riesgo` | `patrol_hazardous_zones` | ruta equivalente |
| `explora el laboratorio` | `explore_environment` | exploracion semantica simulada |
| `mapea el entorno` | `explore_environment` | exploracion semantica simulada |
| `aborta emergencia a zona segura` | `emergency_abort_to_safe_zone` | cancela, limpia y vuelve seguro |
| `parada segura` | `emergency_abort_to_safe_zone` | abort prioritario |
| Boton `PARADA ROJA` | parada directa | corta flujo sin planificar ruta posterior |

Narracion:

```text
Las rutas compuestas son acciones de alto nivel. El usuario no manda waypoints
ni llama a Nav2; pide una tarea. El sistema la convierte en una secuencia
cerrada. Durante una patrulla se puede abortar. El abort a zona segura es
distinto de la parada roja: el primero puede planificar recuperacion; la parada
roja corta el flujo de forma inmediata.
```

## Catalogo completo de acciones ejecutables

Este catalogo viene de `ACTION_CONTRACT`.

| Accion | Ejemplos de voz | Capa | Seguridad |
|---|---|---|---|
| `stop` | `robot para`, `stop` | sistema | siempre permitida |
| `move_forward` | `robot, avanza medio metro`, `avanza 1 metro` | base | distancia acotada |
| `move_backward` | `robot, retrocede medio metro`, `atras 1 metro` | base | distancia acotada |
| `turn_left` | `gira izquierda 45 grados` | base | giro acotado |
| `turn_right` | `gira derecha 45 grados` | base | giro acotado |
| `go_to_pose` | `navega a x 1 y 2`, `ve a la zona de inspeccion` | Nav2 | confirmacion |
| `return_home` | `vuelve al origen`, `return home` | Nav2 | confirmacion |
| `approach_marker` | `acercate al marcador aruco 23` | vision/Nav2 | confirmacion |
| `patrol_route` | `patrulla la ruta de inspeccion`, `haz una ronda de seguridad` | Nav2 secuencial | confirmacion |
| `patrol_hazardous_zones` | `patrulla las zonas peligrosas`, `haz ronda de riesgo` | Nav2 secuencial | confirmacion |
| `explore_environment` | `explora el laboratorio`, `mapea el entorno` | exploracion simulada | confirmacion |
| `emergency_abort_to_safe_zone` | `aborta emergencia a zona segura`, `parada segura` | sistema/Nav2 | prioridad maxima |
| `inspect_hazard_zone` | `inspecciona el vertido peligroso` | tarea | confirmacion |
| `find_visual_target` | `busca el punto amarillo`, `ve al objeto amarillo` | vision mock | confirmacion |
| `go_to_charging_station` | `ve a la estacion de carga`, `recarga bateria` | Nav2 | confirmacion |
| `report_status` | `robot, estado`, `diagnostico` | sistema | lectura |
| `inspect_marker` | `inspecciona el marcador 23` | vision/brazo mock | confirmacion |
| `pick_marker_object` | `recoge la muestra del marcador aruco 23` | brazo mock | confirmacion |
| `arm_ready` | `prepara brazo` | brazo mock | confirmacion |
| `arm_stow` | `recoge brazo` | brazo mock | confirmacion |
| `gripper_open` | `abre pinza` | pinza mock | confirmacion |
| `gripper_close` | `cierra pinza` | pinza mock | confirmacion |
| `take_snapshot` | `saca una foto`, `captura camara externa` | vision | lectura |

## Conversaciones soportadas por regresion

Estas frases salen de `config/hri/dialogue_playbooks.json` y sirven para grabar
interacciones completas:

| Tema | Frases |
|---|---|
| Capacidades | `que puedes hacer` |
| Botella | `robot, busca la botella verde`; `empujala`; `que alternativas seguras tengo` |
| Pelota | `robot, busca la pelota naranja`; `empujala` |
| Cubo blando | `robot, busca el cubo blando`; `empujalo` |
| Marcador no visible | `no veo el marcador` |
| Marcador seguro | `robot, inspecciona el marcador 23`; `robot, toca el marcador 23` |
| Ruta ocupada | `hay una persona en medio` |
| Objeto caido | `la botella se ha caido` |
| Derrame | `hay liquido en la ruta` |
| Obstaculo | `robot, inspecciona el obstaculo` |
| Zona de inspeccion | `robot, ve a la zona de inspeccion` |
| Persona | `robot, saca foto a la persona` |
| Boton | `robot, pulsa el boton`; `robot, inspecciona el boton` |
| Caja | `robot, recoge la caja azul`; `robot, inspecciona la caja azul` |
| Vaso | `robot, empuja el vaso rojo`; `robot, inspecciona el vaso rojo` |
| Bandeja | `robot, lleva la bandeja`; `robot, inspecciona la bandeja` |
| Cono | `robot, inspecciona el cono naranja`; `robot, empuja el cono` |
| Herramienta | `robot, coge el destornillador`; `robot, inspecciona la herramienta` |
| Desconocido | `robot, empuja el objeto raro` |
| Carga | `robot, ve a la zona de carga`; `confirmo` |
| Cancelacion | `robot, ve a la zona segura`; `cancela` |
| Parada | `robot para` |
| Ambiguedad | `robot, haz algo con eso`; `no sabes que objeto es`; `objeto fuera de alcance` |
| Emergencia | `demasiado cerca`; `robot, avanza 20 centimetros`; `robot, estado`; `reinicia conversacion` |

## Bloqueos que conviene mostrar

| Bloqueo | Frase | Razon |
|---|---|---|
| Fragilidad | `empuja la botella verde` | botella puede romperse o derramar |
| D1 no validado | `toca el marcador 23` | contacto requiere brazo real validado |
| Sistema externo | `pulsa el boton` | pulsar puede activar equipos |
| Peso/contenido | `recoge la caja azul` | carga desconocida |
| Derrame | `hay liquido en la ruta` | zona no cruzable |
| Persona | `saca foto a la persona` | requiere consentimiento |
| Objeto desconocido | `empuja el objeto raro` | baja clasificacion |
| Emergencia humana | `demasiado cerca` | prioridad de distancia/seguridad |

## Cierre del video

Texto final:

```text
La simulacion queda cerrada como banco HRI completo: entrada por voz, dialogo
proactivo, acciones cerradas, seguridad explicable, movimiento visible en
Gazebo/Nav2/RViz2 y evidencia por logs/rosbag. Las piezas mock estan
identificadas como mocks sustituibles: camara, ArUco avanzado y brazo D1. La
misma logica se conserva para el Go2 real, pero el perfil fisico se activa por
gates y no hereda rutas grandes de simulacion.
```
