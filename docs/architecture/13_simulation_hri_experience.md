# Politica De Experiencia HRI En Simulacion

## Alcance

Esta politica define como se interpreta, presenta y autoriza una orden HRI en
`SIMULATION` y en `HARDWARE_*`. Complementa la [frontera de ejecucion](05_public_interfaces.md#frontera-de-ejecucion),
la [politica de recuperacion de cobertura](09_scan_first_gate.md) y la
[instantanea semantica](13_semantic_context_snapshot.md). No acredita
movimiento, percepcion ni parada fisicos.

## Estrategia Visual Orbital-First

La fuente visual primaria es una camara orbital externa, fija. Cuando su
health, frescura, `CameraInfo`, TF, calibracion y validacion espacial estan vigentes, el HRI
usa ese campo de vision sin ordenar un giro del Go2. La camara frontal del Go2
es auxiliar y queda disponible para diagnostico o cobertura complementaria; no
desplaza a la orbital como fuente primaria.

La fusion espacial y la decision de seguridad siguen siendo locales: depth/TF,
LiDAR u otra fuente espacial validada pueden localizar observaciones, pero la
autorizacion final continua en `SafetySupervisor`, Nav2, geofence e interlocks.
Una deteccion visual sin localizacion valida sigue siendo informativa y no abre
movimiento ni manipulacion.

El sistema no ejecuta un giro 360 por defecto. Solo inicia recuperacion activa
cuando se pierde cobertura suficiente o falla la validacion de salud, frescura,
calibracion, TF o localizacion. Esa recuperacion es acotada, supervisada y
fail-closed; una solicitud explicita de exploracion puede conservarse como
accion separada, pero no se debe presentar como requisito de cada arranque.

En escenarios simulados conocidos, el lanzamiento publica un inventario inicial
controlado por escenario/semilla. `lab_discovery` puede conservar exploracion
dinamica para probar descubrimiento y dialogo, pero ese flujo no promete una
coordenada Z real ni equivale a calibracion fisica.

El brazo D1 completo existe solo en simulacion para ejercitar el contrato HRI,
las affordances y los estados de manipulacion. En este proyecto no se conectara
ni se instalara un D1 en el Go2 real: cualquier capacidad de brazo en
`HARDWARE_*` permanece congelada y fail-closed de forma permanente.

## Acciones Simuladas Y Evidencia Visual

En `SIMULATION`, las interacciones visibles forman parte del contrato de
experiencia:

| Accion | Evidencia minima observable |
| --- | --- |
| `push_object` | el objeto cambia de pose o estado en el escenario |
| `press_button` | el efector llega al boton y el boton cambia de estado |
| `grasp_object` | el efector y el objeto muestran la secuencia de agarre simulada |
| `take_snapshot` | se conserva una captura del frame orbital vigente |

Cada accion debe dejar una transicion observable y un ciclo trazable de
`action_state`; no basta con un mensaje de texto ni con un cambio interno de
estado. La evidencia es cinematica y de estado simulado: no mide fuerza,
contacto, friccion, carga, tolerancia mecanica ni exito fisico del agarre o de
la pulsacion.

La aproximacion se divide en dos etapas. Nav2 conduce hasta un `stand_off`
especifico para empujar, agarrar o pulsar; despues, un avance cinematico lento
alinea el robot y cierra la distancia de contacto visible. Si el acceso
preferido es rechazado, falla o vence por tiempo, el adaptador prueba candidatos
laterales con margen respecto a otros objetos y al corredor de salida. Una
accion solo entra en su animacion cuando alcanza su envolvente de proximidad.
Al terminar se limpian la navegacion pendiente, el acercamiento y la animacion,
de modo que otra orden pueda empezar sin heredar estado de la anterior.

La acción `take_snapshot` usa el frame vigente de la cámara orbital externa.
La UI y la voz pueden mostrar o describir esa evidencia en lenguaje cotidiano,
con el modo `SIMULATION` siempre visible para una persona no experta. La cámara
Go2 puede complementar el diagnóstico, pero no sustituye el frame orbital como
foto de referencia.

Estas evidencias prueban la representacion cinematica de la simulacion. No
prueban fuerzas, contacto fisico, agarre, pulsacion ni manipulacion reales. En
`HARDWARE_*`, `push_object`, `press_button`, `grasp_object` y el D1 permanecen
bloqueados. El D1 es exclusivamente una capacidad simulada; no existe una
trayectoria de conexion fisica prevista para este proyecto.

## Interpretacion Sin Autoridad De Ejecucion

La ruta es, en este orden:

```text
rules -> modelo local loopback precargado -> Gemini opcional -> rules_fallback o aclaracion
```

- `rules` decide primero y resuelve las frases conocidas sin GPU ni red.
- El modelo local es un proponente opcional en loopback, preparado antes de la
  interaccion; no se descarga ni carga un modelo como efecto de una orden.
- Gemini es el ultimo recurso, solo tras una recuperacion local no aceptada y
  cuando hay red, cuota y configuracion valida. `GEMINI_API_KEY` se conserva
  exclusivamente en `.env`, que esta ignorado por Git; no se registra en
  documentos, logs ni evidencia publica.
- Todos los backends devuelven un candidato validado. Ningun modelo publica ROS
  ni llama a `TaskManager`; la salida debe volver a pasar por parser cerrado,
  grafo, `SafetySupervisor` y la autoridad de ejecucion.

Los controles de configuracion son verificables: `TFG_SEMANTIC_BACKEND=rules`
mantiene la ruta offline; un backend cloud exige `TFG_SEMANTIC_BACKEND=cloud` o
`VOICE_GATEWAY_SEMANTIC_INTERPRETER_BACKEND=cloud_gemini`, mas
`GEMINI_API_KEY`. `VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_FIRST_BEFORE_CLOUD=1`
mantiene la precedencia local. La ausencia de clave, un timeout, una cuota no
disponible o un candidato invalido deben acabar en `rules_fallback` o en una
aclaracion, no en una accion inferida.

## Politica Por Modo

| Aspecto | `SIMULATION` | `HARDWARE_*` |
|---|---|---|
| Seguridad permisiva | Solo con `TFG_SIM_PERMISSIVE=1`; amplia limites de simulacion y elimina confirmaciones de acciones ya permitidas. | No aplica: los perfiles hardware no entran en esta relajacion. |
| Recuperacion de cobertura | El inventario inicial conocido permite empezar sin giro. `lab_discovery` puede explorar dinamicamente; la recuperacion solo se activa si se pierde cobertura o validacion. | La camara orbital fija es primaria si esta calibrada/saludable. La recuperacion activa solo se permite ante perdida de cobertura o validacion y queda fail-closed. |
| Autoejecucion de dialogo | Solo con `VOICE_GATEWAY_SIMULATION_AUTO_EXECUTE_DIALOGUE=1`, modo `SIMULATION`, runtime libre, candidato listo, no bloqueado y sin lock de seguridad. | Nunca elegible, aunque el flag este activo. |
| Confirmaciones e interlocks | Puede relajarse unicamente en la simulacion permisiva descrita. | Se conservan confirmaciones, interlocks, gates de salud, inventario fresco/localizado y autoridad de seguridad. |

La disponibilidad de inventario simulado no convierte sus datos en evidencia
fisica. En particular, no debe reutilizarse para relajar calibracion, fusion
espacial, confirmaciones o interlocks en `HARDWARE_*`.

## Lenguaje Y UI Publicos

La interfaz publica usa lenguaje cotidiano, orientado a la tarea y al estado:
explica que puede hacerse, que falta y la siguiente accion disponible. Evita
exponer al usuario jerga de backends, schemas, ROS, flags o modelos como parte
del flujo normal.

El gateway conserva por separado el mensaje tecnico recibido y construye una
`spoken_response` publica a partir de la accion y la fase observadas. Esa
respuesta puede describir intencion, progreso, bloqueo y siguiente paso, pero
solo una fase `completed` permite afirmar que la tarea termino. Un error de
formato conversacional nunca interrumpe la ingestion del estado runtime.

La informacion tecnica se revela progresivamente: estado y accion inmediata
primero; motivo de bloqueo, evidencia del scan y trazabilidad despues; detalle
de backend y diagnostico en vistas avanzadas. Esta divulgacion no oculta el modo
activo ni una limitacion de seguridad: `SIMULATION` se identifica como tal y
`HARDWARE_*` conserva mensajes claros de confirmacion, bloqueo e interlock.

## Criterios Verificables

Antes de afirmar que la politica esta presente en una revision, comprobar:

1. `POST /api/semantic-interpret` informa un candidato con
   `may_publish_ros=false` y `may_call_task_manager=false`.
2. Sin modelo local o clave cloud, la interpretacion conserva una respuesta por
   reglas o solicita aclaracion; no despacha una accion nueva.
3. En `SIMULATION` con los tres flags anteriores, la autoejecucion solo se
   publica como `dispatched=true` despues de superar los gates de elegibilidad.
4. En cualquier `HARDWARE_*`, esa misma ruta informa
   `auto_execution.eligible=false` y mantiene las confirmaciones e interlocks.
5. La perdida de cobertura o validacion en hardware activa recuperacion y deja
   el flujo fail-closed; la revision del operador no sustituye salud, frescura,
   calibracion ni localizacion espacial.
6. D1 solo se ofrece como brazo completo en simulacion; en hardware la UI lo
   muestra permanentemente congelado/bloqueado.
7. La UI muestra el modo y el siguiente paso sin presentar la simulacion como
   capacidad de hardware.
8. Una acción simulada de empujar, pulsar o agarrar deja una cinemática visible
   y `action_state` trazable; una foto se toma del frame orbital vigente. Ningún
   resultado se etiqueta como fuerza o contacto físico real.
9. Un fallo de la primera aproximacion a un objeto conserva candidatos
   alternativos y no completa la interaccion a distancia; tras una terminal se
   puede encadenar otra accion sin reiniciar el runtime.
10. La respuesta hablada terminal procede del `action_state` observado y nunca
    afirma exito antes de `phase=completed`.

Los smokes y tests de contrato pueden demostrar estas propiedades de software,
pero no sustituyen una validacion presencial del robot, sensores, cobertura del
barrido, calibracion ni parada fisica.
