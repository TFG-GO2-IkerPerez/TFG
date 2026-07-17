# Roadmap final: asistente general de laboratorio

Estado: plan maestro de desarrollo tras el cambio de enfoque del **2026-05-29**.

> **Actualizacion de vigencia (2026-07-17).** Las fases que proponen D1 real o
> su activacion en Go2 son historicas y quedan superadas: D1 se demuestra solo
> en Gazebo, sin conexion ni publicacion hacia hardware Go2. La camara orbital
> externa es primaria cuando existe; la camara Go2 es auxiliar. Un 360 solo es
> fallback acotado y justificado por cobertura LiDAR o percepcion.
> `SafetySupervisor` y `action_state` son la verdad de autorizacion y resultado.

## Objetivo final

El objetivo final del TFG es construir una capa HRI para que una persona sin conocimientos de robotica pueda interactuar con el sistema Go2-D1 de forma natural, guiada y segura.

El robot no se presenta como un robot de seguridad ni como un ejecutor pasivo de comandos. Se presenta como un asistente general de laboratorio:

- pregunta que tarea se quiere realizar;
- entiende lenguaje natural;
- propone opciones realistas;
- diferencia objetos y riesgos;
- explica por que bloquea acciones;
- mantiene contexto de tarea;
- ejecuta solo acciones cerradas y auditables;
- adapta lo permitido al perfil `SIMULATION` o `HARDWARE`.

## Decision tecnica principal

No se construye un LLM que controle el robot.

La arquitectura objetivo es:

```text
Usuario
  -> voz/texto
  -> ASR
  -> DialogueManager proactivo
  -> grafo HRI cerrado
  -> parser/contrato de acciones
  -> SafetySupervisor
  -> TaskManager
  -> runtime SIMULATION o HARDWARE
```

No se activa ningun modelo real como parte del runtime actual. La inteligencia aparente se consigue con un orquestador cerrado, memoria corta, ontologia de objetos, grafo de estados y reglas auditables. Si en una fase futura se evalua un modelo externo, solo podra devolver candidatos de intencion con esquema estricto; nunca controlara ROS ni desbloqueara seguridad.

## Fase 0. Reencuadre formal del proyecto

Objetivo: cambiar el discurso del TFG.

Entregables:

- resumen tecnico actualizado;
- argumento tecnico;
- diagrama de arquitectura HRI;
- tabla de frontera entre inteligencia aparente y control cerrado;
- documentos `22_Asistente_proactivo_y_grafo_HRI.md` y este roadmap.

Criterio de exito:

- se puede explicar que el valor no es solo mandar ordenes por voz, sino permitir interaccion natural, proactiva y segura con un robot complejo.

## Fase 1. Congelar base estable

Objetivo: conservar la demo que ya funciono.

Elementos a preservar:

- Ubuntu 22.04;
- ROS2 Humble;
- CycloneDDS;
- Gazebo;
- RViz2;
- Nav2;
- FastAPI;
- panel web `/demo`;
- TurtleBot3 simulado;
- mocks de vision y brazo;
- parada extrema;
- perfiles `SIMULATION` y `HARDWARE`;
- scripts e iconos `V2`;
- smokes de voz, Nav2, contrato y stress.

Entregables:

- documentacion de relanzamiento;
- tests de regresion;
- tag o commit de base estable;
- separacion clara entre demo estable y desarrollo experimental.

Criterio de exito:

- siempre se puede volver a una version presentable aunque una fase nueva este a medio camino.

## Fase 2. Supergrafo HRI de interaccion

Objetivo: dar estado y continuidad al asistente.

Estados principales:

- `idle`;
- `goal_selection`;
- `object_requested`;
- `object_detected`;
- `object_affordance_menu`;
- `navigation_confirm`;
- `navigating`;
- `manipulation_confirm`;
- `blocked_or_unknown`;
- `task_complete`;
- `free_conversation`.

Entregables:

- `config/hri/proactive_assistant_graph.json`;
- `DialogueManager`;
- `/api/dialogue-turn`;
- `/api/dialogue-state`;
- `/api/dialogue-reset`;
- `/api/assistant-capabilities` como matriz viva de capacidades, perfiles y objetos;
- contratiempos cerrados para marcador no visible, zona ocupada, objeto fuera de alcance, percepcion ambigua y usuario incomodo;
- tests de transicion;
- confirmacion y cancelacion de accion candidata sin ejecutar ROS directamente.

Criterio de exito:

- frases como "ve a la botella verde" no se quedan en una accion aislada; generan respuesta, opciones posteriores y bloqueos coherentes.

## Fase 3. Ontologia de objetos y sentido comun

Objetivo: que el robot reaccione distinto segun el objeto.

Objetos iniciales:

- botella;
- pelota;
- marcador ArUco;
- boton;
- caja;
- persona;
- obstaculo;
- objeto desconocido.

Reglas base:

| Objeto | Permitido | Bloqueado |
| --- | --- | --- |
| Botella | foto, inspeccion, agarre si D1 validado | empujar, patear, arrastrar |
| Pelota | foto, acercarse, empuje suave si area despejada | agarrar sin herramienta validada |
| Marcador | leer ID, foto, referencia visual | contacto fisico hasta validar D1 |
| Boton | foto, inspeccion | pulsar sin permiso y D1 validado |
| Caja | foto, inspeccion, aproximacion si zona validada | empujar, patear, transportar sin D1 validado |
| Persona | conversacion, descripcion, pedir permiso, distancia de seguridad | foto, seguimiento, contacto o aproximacion sin consentimiento |
| Obstaculo | foto, inspeccion, marcar zona bloqueada, evitar si Nav2 esta validado | empujar, patear, trepar o cruzar |
| Desconocido | foto, pedir etiqueta, inspeccion sin contacto | empujar, agarrar, patear, pulsar |

Entregables:

- catalogo de affordances;
- tests por objeto;
- respuestas explicativas;
- exposicion en `/api/assistant-graph` y `/api/assistant-capabilities`.

Criterio de exito:

- "empuja la botella" queda bloqueado con motivo;
- "empuja la pelota" se convierte en candidata limitada y confirmable;
- "toca la etiqueta" ofrece lectura/foto y bloquea contacto fisico;
- "saca foto a la persona" queda bloqueado hasta tener consentimiento;
- "inspecciona el obstaculo" produce una candidata de solo lectura.

## Fase 4. Contrato completo de acciones

Objetivo: que cada capacidad este documentada, parseada, validada y testeada.

Grupos:

- conversacion: preguntar tarea, explicar capacidades, explicar bloqueo;
- lectura: estado, camara, snapshot, rosbag, entorno conocido;
- base manual: avanzar, retroceder, girar, parar;
- navegacion simulada: ir a punto, volver, patrullar, explorar;
- percepcion: buscar objeto, leer marcador, inspeccionar;
- brazo mock/futuro: preparar, replegar, pinza, agarre mock;
- seguridad: stop, parada extrema, abort, geofence, velocity clamp.

Entregables:

- `/api/action-contract`;
- `/api/hri-contract-audit` como matriz viva de acciones, perfiles y affordances;
- `docs/usuario/19_Catalogo_acciones_HRI.md`;
- smoke de catalogo completo;
- matriz accion/perfil.

Criterio de exito:

- ninguna orden ejecutable existe solo en codigo; todas estan en contrato y tests.

## Fase 5. Router semantico determinista

Objetivo: mejorar la comprension sin depender de un modelo real.

Capas:

- reglas locales siempre disponibles;
- normalizador de texto;
- sinonimos y aliases por objeto;
- gramatica cerrada de acciones;
- memoria corta de sesion;
- catalogo de ejemplos por accion;
- tests de cobertura de frases;
- fallback seguro si la frase queda fuera del grafo.

Salida esperada del router:

```json
{
  "intent": "object_interaction",
  "object_class": "bottle",
  "object_color": "green",
  "requested_action": "push",
  "confidence": 0.82
}
```

Reglas:

- JSON schema obligatorio;
- acciones fuera del contrato se bloquean;
- no se aceptan coordenadas libres sin validacion;
- SafetySupervisor sigue siendo la autoridad.
- no hay llamadas a OpenAI/Gemini ni dependencia de API externa en esta fase.

Criterio de exito:

- la demo funciona offline con reglas locales;
- el orquestador mantiene conversacion contextual;
- cualquier extension futura sigue sin controlar ROS directamente.

Estado implementado:

- frame cerrado publicado por `/api/dialogue-turn`;
- JSON Schema estricto versionado en `config/hri/semantic_frame.schema.json`;
- descubrimiento del contrato por `/api/semantic-frame-schema`;
- validacion offline con `scripts/smoke_hri_semantic_schema.sh`;
- handoff confirmado y anti-replay por `/api/dialogue-execute`.

## Fase 6. Voz bidireccional

Objetivo: que el robot responda por voz.

Capas:

- Piper local en Ubuntu como backend recomendado del producto;
- respuesta textual si Piper no esta disponible, sin fallback automatico del navegador;
- TTS cloud solo como opcion futura, nunca como dependencia base;
- altavoz Go2 solo si el canal real se valida;
- fallback textual.

Entregables:

- servicio `TTSService`;
- endpoints `/api/tts/status`, `/api/tts/speak` y `/api/tts/audio/{filename}`;
- bootstrap y doctor de Piper local;
- boton "hablar respuesta";
- auto-voz configurable;
- logs de respuesta hablada.

Estado actual:

- TTS con Piper local como unica voz automatica (sin fallback del navegador); si Piper no da audio se muestra texto;
- Piper incorporado como backend local configurable mediante `VOICE_GATEWAY_TTS_BACKEND=piper`;
- no consume API externa;
- no toca altavoz ni CPU del Go2;
- es sustituible por altavoz Go2 cuando exista canal real validado.

Criterio de exito:

- el usuario habla, el sistema transcribe, interpreta y responde oralmente con una opcion o bloqueo.

## Fase 7. Interfaz HRI profesional

Objetivo: hacer el sistema usable por una persona no tecnica.

La vista principal debe mostrar:

- modo activo;
- estado del robot;
- texto reconocido;
- intencion;
- respuesta proactiva;
- opciones sugeridas;
- seguridad;
- confirmacion;
- tarea activa;
- historial;
- entorno conocido;
- parada extrema.

Regla:

- JSON solo en panel tecnico plegable.

Criterio de exito:

- en una sesion tecnica se entiende el sistema sin terminal.

## Fase 8. Simulacion V3 rica y semantica

Objetivo: que Gazebo/RViz representen tareas de laboratorio realistas.

Elementos:

- zona segura;
- estacion de carga;
- zona de inspeccion;
- botella verde;
- pelota naranja;
- boton;
- caja;
- marcadores ArUco;
- pasillos;
- obstaculos;
- zona bloqueada;
- punto de recuperacion.

Criterio de exito:

- las ordenes de alto nivel producen cambios visibles en Gazebo/RViz y en el panel HRI.

## Fase 9. Mocks realistas sustituibles

Objetivo: simular sin mentir.

Mocks:

- camara `sensor_msgs/msg/Image`;
- ArUco;
- objeto detectado;
- D1 con `JointState`;
- gripper;
- snapshot;
- marcador semantico RViz.

Criterio de exito:

- sustituir mock por hardware real no requiere cambiar el dialogo ni el contrato.

## Fase 10. Seguridad y stress

Objetivo: fallar de forma controlada.

Pruebas:

- destino fuera de geofence;
- obstaculo inalcanzable;
- cinco ordenes contradictorias;
- parada durante patrulla;
- intento de empujar botella;
- intento de brazo en hardware seguro;
- navegacion real sin mapa.

Criterio de exito:

- el sistema no se queda colgado, no mezcla perfiles y siempre deja evidencia.

## Fase 11. Laboratorio real sin movimiento

Objetivo: primera sesion segura con Go2.

Permitido:

- Ethernet;
- CycloneDDS;
- topics;
- camara;
- snapshot;
- rosbag;
- estado;
- parada logica.

Bloqueado:

- movimiento;
- navegacion;
- brazo;
- contacto fisico.

Criterio de exito:

- el robot real se observa y documenta sin riesgo fisico.

## Fase 12. Micro-movimiento real

Objetivo: primeros movimientos controlados.

Condiciones:

- supervisor presente;
- mando fisico disponible;
- parada real validada;
- zona despejada;
- adaptador Unitree revisado;
- logs activos.
- `TFG_GO2_REAL_MOTION_ENABLE=1`;
- `TFG_GO2_COMMAND_TRANSPORT=audit_log` durante ensayo;
- `ros2_topic` solo tras validar bridge, exportar `TFG_GO2_ALLOW_SUPERVISED_PUBLISH=1`, apuntar `TFG_GO2_GATE_REPORT_PATH` al informe presencial completo y conservar `/tfg/go2/high_level_command` como bridge fijo.

Acciones:

- avanzar 10-20 cm;
- retroceder 10 cm;
- girar 10-15 grados;
- stop.

Criterio de exito:

- el robot se mueve poco, lento, medible y se detiene siempre.

## Fase 13. Percepcion real basica

Objetivo: usar vision disponible sin esperar YOLO avanzado.

Primero:

- camara interna;
- camara externa si existe;
- snapshots;
- ArUco;
- colores simples;
- etiquetas fisicas;
- actualizacion de entorno conocido.

Criterio de exito:

- el robot reconoce referencias simples y el dialogo las usa como objetivos validados.

## Fase 14. Navegacion real con mapa pequeno

Objetivo: pasar de micro-movimiento a navegacion acotada.

Necesario:

- mapa pequeno;
- TF estable;
- odom estable;
- geofence real;
- costmaps revisados;
- parada validada.
- `TFG_GO2_REAL_NAV_ENABLE=1`;
- destino dentro del geofence medido.

Criterio de exito:

- el robot navega entre dos o tres puntos cercanos sin rutas grandes ni autonomia peligrosa.

## Fase 15. Brazo D1 real (historica, superada)

Objetivo: conectar la capa HRI con el TFG del brazo cuando exista contrato.

Pasos:

- mantener `MockArmRuntime`;
- definir `D1MoveItRuntime`;
- poses nombradas;
- abrir/cerrar pinza;
- preparar/replegar;
- agarre basico;
- bloqueo por defecto en hardware.
- activacion presencial con `TFG_GO2_REAL_ARM_ENABLE=1` (historial superado;
  no activa D1 en Go2).

Criterio de exito:

- el brazo se integra cambiando runtime, no reescribiendo el dialogo.

## Fase 16. Sim-to-real definitivo

Objetivo: cambiar de simulacion a hardware por configuracion.

Modos:

- `SIMULATION`;
- `HARDWARE_SAFE_LAB`;
- `HARDWARE_MICRO_LAB`;
- `HARDWARE_MAPPED_LAB`;
- `HARDWARE_ARM_LAB`;
- `HARDWARE_FULL_LAB`.

Criterio de exito:

- misma interfaz y mismo contrato; permisos distintos por perfil.

## Fase 17. Evidencia y evaluacion

Objetivo: convertir el proyecto en memoria defendible.

Registrar:

- audio;
- transcripcion;
- intencion;
- respuesta;
- decision de seguridad;
- accion;
- runtime;
- resultado;
- rosbag;
- snapshots;
- errores.

Metricas:

- comandos entendidos;
- bloqueos correctos;
- latencia ASR;
- latencia de dialogo;
- acciones ejecutadas;
- paradas correctas.

Criterio de exito:

- hay resultados medibles, no solo una demo.

## Fase 18. Experimentos finales

Experimentos:

- usuario experto frente a usuario no experto;
- comandos directos frente a dialogo proactivo;
- objeto fragil frente a objeto empujable;
- simulacion frente a robot real read-only;
- stress de seguridad;
- micro-movimiento real.

Criterio de exito:

- la memoria puede defender mejoras en usabilidad y seguridad.

## Fase 19. Exposicion tecnica final

Secuencia ideal:

1. el asistente saluda;
2. el usuario pide una tarea abierta;
3. el sistema interpreta;
4. pregunta o propone opciones;
5. ejecuta una tarea en simulacion;
6. bloquea una accion peligrosa;
7. muestra camara/snapshot;
8. cambia a perfil real seguro;
9. muestra observabilidad del Go2;
10. ejecuta micro-movimiento solo si esta homologado;
11. demuestra parada extrema.

## Resultado final esperado

El TFG queda completo cuando existen:

- asistente conversacional proactivo;
- voz de entrada y salida;
- grafo HRI cerrado;
- catalogo de acciones auditado;
- sentido comun por objeto;
- UI profesional;
- simulacion rica;
- mocks sustituibles;
- Go2 real read-only;
- micro-movimiento seguro validado;
- ArUco real basico;
- integracion D1 preparada;
- smokes;
- rosbag;
- documentacion;
- metricas;
- pauta de entrega tecnica.
