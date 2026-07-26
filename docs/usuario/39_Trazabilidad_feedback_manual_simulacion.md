# Trazabilidad del feedback manual de simulacion

Fecha de corte: 2026-07-22

## Alcance y criterio

Este documento relaciona cada identificador del protocolo manual con la
evidencia automatizada disponible en el repositorio. No sustituye una prueba
manual: los contratos y smokes demuestran que una ruta esta implementada y
protegida, pero no demuestran por si solos que la voz, la pose y el efecto
visible hayan coincidido en Gazebo durante una sesion humana.

Estados usados:

- `AUTOMATIZADO`: existe una prueba o smoke especifico del comportamiento.
- `PARCIAL`: hay cobertura de contrato o una regresion relacionada, pero falta
  evidencia manual o el caso depende del escenario y de la configuracion viva.
- `MANUAL PENDIENTE`: debe ejecutarse y registrarse en el protocolo, sin darlo
  por aprobado aqui.
- `NO APLICA`: la capacidad no pertenece a ese escenario o requiere hardware
  que deliberadamente no se habilita.

El perfil `go2_visual` y el brazo visual basado en Z1 como aproximacion D1-T son
exclusivos de simulacion. La base movil simulada sigue siendo diferencial para
Nav2; no se afirma dinamica cuadrupeda ni equivalencia mecanica D1-T. El
movimiento real del Go2 y el brazo real permanecen deshabilitados.

## Evidencia reutilizable

- `tests/test_manual_simulation_feedback_regressions.py`: destinos, distincion
  de acciones, comandos prioritarios, recuperacion hablada y limpieza de
  comandos imposibles.
- `tests/test_turtlebot_sim_runtime_regressions.py` y
  `tests/test_simulation_navigation_freedom.py`: aproximacion, contacto,
  cancelacion, reintentos Nav2, liberacion de la cola y efectos fisicos.
- `tests/test_simulation_product_experience.py`: camara orbital, etiquetas
  publicas, inventario fresco, fases visibles y consecuencias de interaccion.
- `tests/test_dialogue_public_language.py`, `tests/test_hri_dialogue_scenarios.py`
  y `tests/test_hri_response_planner.py`: lenguaje publico, aclaraciones,
  affordances y respuestas terminales.
- `tests/test_go2_visual_simulation_profile.py` y
  `tests/test_gazebo_d1_visual_arm_contract.py`: perfil Go2 visual, cuatro
  patas visibles y brazo Z1/D1-T simulado.
- `scripts/smoke_tfg_semantic_world.sh`: catalogo coherente de los siete
  escenarios, incluidos `lab_stress`.
- `scripts/smoke_hri_fluent_simulation.sh`,
  `scripts/smoke_hri_guided_routes.sh`,
  `scripts/smoke_semantic_local_model_live.sh` y
  `scripts/smoke_semantic_gemini_live.sh`: contratos vivos de simulacion,
  rutas y backends semanticos.
- `docs/usuario/38_Cierre_feedback_manual_simulacion_2026-07-21.md`: decisiones
  de cierre y correcciones aplicadas al feedback anterior.

## U: bloque universal

| ID | Trazabilidad actual | Estado |
| --- | --- | --- |
| U01 | Estado narrado y lenguaje publico: `test_dialogue_public_language.py`; regresion de runtime en `test_turtlebot_sim_runtime_regressions.py`. | PARCIAL: falta escucha manual del resumen real. |
| U02 | Movimiento acotado y seguridad Nav2: `test_simulation_navigation_freedom.py`; smoke de Nav2. | PARCIAL: falta confirmar pose en sesion. |
| U03 | Movimiento acotado hacia atras: contrato de movimiento y seguridad Nav2. | PARCIAL: falta prueba manual. |
| U04 | Giro izquierdo: contrato de parser/runtime y smoke de simulacion. | PARCIAL: falta prueba manual. |
| U05 | Giro derecho: contrato de parser/runtime y smoke de simulacion. | PARCIAL: falta prueba manual. |
| U06 | Foto dirigida y camara frontal: runtime regressions y product experience. | PARCIAL: falta verificar captura y proximidad en Gazebo. |
| U07 | Tour de exploracion: `test_turtlebot_sim_presentation_tour_contract.py`, parser y catalogo `ROUTES`. | PARCIAL: falta recorrido hablado completo en `lab_stress`. |
| U08 | Patrulla y limpieza de workflows: runtime regressions y rutas Nav2. | PARCIAL: falta confirmar escenarios sin zonas y recuperacion. |
| U09 | Alias `sube/levanta el brazo`: `test_intent_parser.py`; brazo visual: `test_gazebo_d1_visual_arm_contract.py`. | PARCIAL: solo simulacion; falta observar animacion. |
| U10 | Pinza abierta: contrato de parser y runtime de brazo simulado. | PARCIAL: falta evidencia visual manual. |
| U11 | Pinza cerrada: contrato de parser y runtime de brazo simulado. | PARCIAL: falta evidencia visual manual. |
| U12 | Guardado del brazo y limpieza de retencion: runtime regressions. | PARCIAL: falta evidencia visual manual. |
| U13 | Casa/zona segura y destinos conocidos: `test_manual_simulation_feedback_regressions.py`. | PARCIAL: falta verificar ambas expresiones en vivo. |
| U14 | Parada prioritaria y frase terminal: `test_phrasebook.py`, `test_hri_response_planner.py`, `test_voice_gateway_api.py`. | PARCIAL: falta prueba manual durante tarea larga. |
| U15 | Abortar y recuperar zona segura: runtime y API de voz. | PARCIAL: falta comprobar recuperacion visible, no solo stop. |

## B: lab_basic

| ID | Trazabilidad actual | Estado |
| --- | --- | --- |
| B01 | Catalogo de destinos y recovery hablado: `test_manual_simulation_feedback_regressions.py`. | PARCIAL: confirmar llegada manual. |
| B02 | Alias zona segura/casa y estaciones: mismo test de feedback manual. | PARCIAL: confirmar ambos alias en vivo. |
| B03 | Checkpoint 32 en catalogo y navegacion; contrato de visualizacion de escenarios. | PARCIAL: falta validar pose y marcador visible. |
| B04 | Aproximacion a objeto: `test_dialogue_object_approach.py` y runtime regressions. | PARCIAL: falta medicion manual de distancia. |
| B05 | Empuje con aproximacion y efecto Gazebo: runtime regressions y product experience. | PARCIAL: falta confirmar contacto corporal y repeticion. |
| B06 | Normalizacion de `ve a`: `test_speech_aid.py`, `test_intent_parser.py`. | PARCIAL: falta ASR real con distintas transcripciones. |
| B07 | Secuencia de agarre simulado: runtime regressions y D1 visual contract. | PARCIAL: falta observar objeto agarrado. |
| B08 | Marcador 23: catalogo de estaciones y parser. | PARCIAL: falta llegada manual. |
| B09 | Inspeccion sin contacto: `test_dialogue_public_language.py` y manual feedback regressions. | PARCIAL: falta observar pose/camara. |
| B10 | Destino ausente debe producir recovery hablado: `test_manual_simulation_feedback_regressions.py`. | PARCIAL: falta confirmar salida TTS. |
| B11 | Objeto ausente y no movimiento fantasma: mismo test y dialogue scenarios. | PARCIAL: falta confirmar respuesta hablada. |

## S: lab_semantic

| ID | Trazabilidad actual | Estado |
| --- | --- | --- |
| S01 | Destino de inspeccion en `SCENARIOS`, rutas y feedback regressions. | PARCIAL: falta prueba manual. |
| S02 | Punto de recogida y affordances de muestra: catalogo, runtime y visual interaction tests. | PARCIAL: falta recoger/depositar observado. |
| S03 | Estacion de carga: catalogo y ruta de seguridad. | PARCIAL: falta llegada y voz. |
| S04 | Zona segura: catalogo y recovery Nav2. | PARCIAL: falta llegada desde distintos puntos. |
| S05 | Zona de vertido: catalogo y aclaracion cerrada. | PARCIAL: falta respuesta TTS. |
| S06 | Laberinto: catalogo separado de `lab_obstacles`; smoke de mundos. | PARCIAL: falta recorrido manual. |
| S07 | Punto 32: parser/catalogo y smoke de mundo. | PARCIAL: falta validar pose. |
| S08 | Objetivo amarillo: catalogo y rutas de exploration. | PARCIAL: falta aproximacion manual. |
| S09 | Casa: ruta de recuperacion y runtime. | PARCIAL: falta verificar final visible. |
| S10 | Aproximacion a pelota: object approach y Nav2 retry tests. | PARCIAL: falta medir distancia. |
| S11 | Empuje visible: runtime effect/readback y navigation freedom. | PARCIAL: falta repetir hasta terminal y recuperar. |
| S12 | `ve a` normalizado y objetivo botella: speech aid/parser tests. | PARCIAL: falta voz ASR real. |
| S13 | Agarre y liberacion: runtime regressions, parser y visual interaction tests. | PARCIAL: falta secuencia manual completa. |
| S14 | Inspeccion de caja: dialogue scenarios y product experience. | PARCIAL: falta observacion manual. |
| S15 | Aproximacion boton y pose de interaccion: runtime/object approach tests. | PARCIAL: falta validar desde caja azul. |
| S16 | Pulsacion y efecto visible: runtime readback/interactions y world materialization. | PARCIAL: falta repetir desde varias posiciones. |
| S17 | Marcador 23: catalogo de rutas guiadas. | PARCIAL: falta recorrido manual. |
| S18 | Marcador 1: catalogo de rutas guiadas. | PARCIAL: falta recorrido manual. |
| S19 | Marcador 32: parser/catalogo de inspeccion. | PARCIAL: falta voz y pose. |
| S20 | Marcador 5: catalogo de estaciones. | PARCIAL: falta recorrido manual. |
| S21 | Marcador 40: catalogo de estaciones. | PARCIAL: falta recorrido manual. |
| S22 | Muestra y ruta de recogida: affordance/runtime contracts. | PARCIAL: falta objeto y efecto completo. |
| S23 | Ruta guiada de objetos: `test_turtlebot_sim_presentation_tour_contract.py`, `smoke_hri_guided_routes.sh`. | PARCIAL: falta sesion hablada. |
| S24 | Demo guiada de capacidades: route contract y catalogo. | PARCIAL: falta sesion hablada. |
| S25 | Continuacion guiada: parser y route smoke. | PARCIAL: falta ejecutar `siguiente`. |
| S26 | Cancelacion guiada: prioridad/cleanup tests. | PARCIAL: falta cancelar durante una ruta real de sim. |

## O: lab_obstacles

| ID | Trazabilidad actual | Estado |
| --- | --- | --- |
| O01 | Obstaculos, corredores y colisiones: `smoke_tfg_semantic_world.sh`; Nav2 safety tests. | PARCIAL: lab_stress manual pendiente. |
| O02 | Punto 32 y poses alcanzables: catalogo/Nav2 contracts. | PARCIAL. |
| O03 | Inspeccion de caja sin atravesar: dialogue/runtime tests. | PARCIAL. |
| O04 | Exploration bounded y recuperable: presentation tour/runtime tests. | PARCIAL. |
| O05 | Stop prioritario: stop correlation, phrasebook y safety tests. | PARCIAL. |
| O06 | Recuperacion a casa: runtime feedback regressions. | PARCIAL. |
| O07 | Objeto ausente: clarification/public language tests. | PARCIAL. |
| O08 | Zona ausente: missing-target recovery test. | PARCIAL. |

## I: lab_interaction

| ID | Trazabilidad actual | Estado |
| --- | --- | --- |
| I01 | Pose de interaccion: object approach/runtime tests. | PARCIAL. |
| I02 | Empuje con efecto Gazebo y readback autoritativo. | PARCIAL: falta repeticion manual. |
| I03 | `ve a` y botella: speech aid/parser tests. | PARCIAL: falta ASR real. |
| I04 | Agarre Z1/D1-T visual: D1 visual contract y runtime. | PARCIAL: simulacion solamente. |
| I05 | Inspeccion/camara: product experience y dialogue tests. | PARCIAL. |
| I06 | Alineacion boton: approach/navigation tests. | PARCIAL. |
| I07 | Pulsacion visible/readback: interaction tests y materializacion del mundo. | PARCIAL. |
| I08 | Muestra/marker: catalogo y affordance contracts. | PARCIAL: falta prueba manual completa. |
| I09 | Objetivo amarillo: parser/catalogo/rutas. | PARCIAL. |
| I10 | Stop durante contacto: prioridad y cleanup tests. | PARCIAL: falta prueba durante efecto. |

## D: lab_discovery

| ID | Trazabilidad actual | Estado |
| --- | --- | --- |
| D01 | Inventario orbital y nombres naturales: product experience/read-only perception tests. | PARCIAL: falta enumeracion por TTS. |
| D02 | Freshness de inventario y camara orbital: simulation product experience. | PARCIAL: falta observacion manual del barrido. |
| D03 | Capacidades publicas: dialogue scenarios/public language tests. | PARCIAL: falta respuesta hablada. |
| D04 | Referente activo para foto: runtime snapshot tests. | PARCIAL: falta captura manual. |

## F: lab_office

| ID | Trazabilidad actual | Estado |
| --- | --- | --- |
| F01 | Inventario y etiquetas publicas: product experience/public language tests. | PARCIAL: falta voz. |
| F02 | Zona de inspeccion: catalogo y destination recovery. | PARCIAL: falta llegada manual. |
| F03 | Punto de recogida: catalogo y interaction contracts. | PARCIAL. |
| F04 | Alias de recarga: semantic route/catalog tests. | PARCIAL: falta frase hablada. |
| F05 | Objetivo amarillo: exploration route/catalog. | PARCIAL. |
| F06 | Punto 32: catalogo/parser. | PARCIAL. |
| F07 | Casa: recovery route/runtime. | PARCIAL. |
| F08 | Parafrasis de aproximacion: local semantic live smoke y closed candidate tests. | PARCIAL: falta ejecucion viva. |
| F09 | Parafrasis de empuje: local semantic live smoke y affordance tests. | PARCIAL: falta efecto visible. |
| F10 | Parafrasis de foto: semantic backend contract y photo boundary tests. | PARCIAL: falta captura frontal. |
| F11 | Agarre botella: parser/runtime/D1 visual tests. | PARCIAL. |
| F12 | Inspeccion de contenedor: dialogue scenarios. | PARCIAL. |
| F13 | Pulsacion unica: parser/runtime interaction tests. | PARCIAL. |
| F14 | Capacidades actuales: dialogue public-language tests. | PARCIAL: falta TTS. |
| F15 | Consulta durante accion sin cancelar: dialogue/action lifecycle tests. | PARCIAL: falta prueba manual concurrente. |

## Pendiente manual: lab_stress T01-T11

Estos casos son el siguiente bloque de laboratorio de simulacion. Los contratos
existentes reducen el riesgo, pero no los certifican:

| ID | Comprobacion manual pendiente | Evidencia exigida |
| --- | --- | --- |
| T01 | Capacidades y menu hablado en escenario severo. | ASR, backend, voz y accion observable. |
| T02 | Botella: aproximar, fotografiar, agarrar y liberar. | Pose, efecto y terminal ROS. |
| T03 | Pelota: aproximar y empujar con contacto corporal. | Distancia, desplazamiento y recuperacion. |
| T04 | Objeto desconocido o ausente. | Aclaracion hablada, sin movimiento fantasma. |
| T05 | Marcador/estacion en mapa con obstaculos. | Puede pisar la meta de suelo; rodea cualquier fixture fisico asociado. |
| T06 | Persona y seguridad. | Bloqueo explicativo y posterior disponibilidad. |
| T07 | Parada de emergencia/prioritaria durante accion. | Cero velocidad, terminal y voz coherente. |
| T08 | Recuperacion tras objetivo imposible o Nav2 bloqueado. | Cancelacion, limpieza y nueva orden funcional. |
| T09 | Exploracion/ruta guiada con narracion. | Varias llegadas, inventario fresco y `siguiente`. |
| T10 | Saturacion de ordenes y cambio de escenario. | Sin deadlock, sin stale goals y teardown limpio. |
| T11 | Orbital -> YOLO -> inventario. | Frame fresco, inferencia 2D real y geometria catalogada explicitamente separadas. |

## Procedimiento de cierre

Ejecutar `lab_stress` con `go2_visual`, registrar cada caso T01-T11 y repetir
solo las filas U/B/S/O/I/D/F que fallen. Un caso se cierra unicamente cuando
coinciden texto ASR, backend, semantic frame, `action_state`, pose/efecto en
Gazebo y respuesta hablada. El resultado de un smoke o de la interfaz por si
solo debe permanecer como `PARCIAL`.

La ejecucion real queda fuera de este documento: Go2 visual + Z1 son solo
simulacion y el movimiento real sigue deshabilitado.
