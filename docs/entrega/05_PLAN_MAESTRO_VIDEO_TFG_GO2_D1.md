# Plan Maestro Del Video TFG Go2-D1

Estado: aprobado y preparado para producción por tomas. La escena YOLO debe
cerrar su validación viva en cada sesión antes de grabarse.

Fecha de auditoría: 2026-07-29

Repositorio: `/home/tfgold/TFG/TFG`

Base auditada: `52d114c`. Cada toma debe registrar además el `HEAD` y el estado
real del worktree en su manifiesto; esta guía no convierte cambios sin commit en
una release canónica.

Rama: `feature/manual-simulation-feedback`

## 1. Decisión Ejecutiva

La demostración debe construirse alrededor de una sola historia:

> Una persona expresa una intención; el sistema la transcribe, interpreta,
> contextualiza y valida; solo entonces una tarea admitida atraviesa el límite
> hacia ROS 2 y produce una consecuencia observable.

La propuesta recomendada no es un único registro continuo de todo el escritorio.
Es una producción por tomas, ensamblada después, con tres productos:

1. **Vídeo principal de defensa, 8-10 minutos.**
   Explica la aportación HRI con voz real, simulación, percepción, navegación,
   seguridad y límites.
2. **Resumen de 75-90 segundos.**
   Reutiliza las mejores tomas para portada, tutor, exposición o repositorio.
3. **Anexo técnico de 12-15 minutos.**
   Conserva más detalle de RViz, YOLO, estados, fallos cerrados y
   reproducibilidad.

El vídeo principal se grabará a partir de escenas independientes. No debe
depender de que una sesión de nueve minutos salga perfecta de principio a fin.

### Secuencia Operativa Para Grabar Hoy

Antes de levantar la simulación:

```bash
cd /home/tfgold/TFG/TFG
./scripts/video_visualizers.sh start
./scripts/video_obs_prepare.sh
./scripts/video_preflight.sh --require-obs-live
```

Después:

1. Abrir `V2 00 Centro de Control`.
2. Confirmar `SIMULATION`.
3. Elegir `lab_semantic`, `lab_discovery`, `lab_office` o el escenario de la
   toma.
4. Pulsar `Levantar todo` y esperar a que runtime, gateway, voz y simulación
   indiquen disponibilidad.
5. Ejecutar el gate vivo antes de la escena YOLO:

   ```bash
   ./scripts/video_preflight.sh --require-live-yolo --require-obs-live
   ```

6. Seleccionar la escena YOLO ya compuesta en OBS:

   ```bash
   ./scripts/video_obs_scene.sh 05_ORBITAL_YOLO
   ```

El gate vivo exige RGB orbital, una detección real, inventario, health e imagen
anotada con el mismo frame. No publica ROS ni autoriza movimiento. Si no alcanza
PASS, se graban las demás escenas y se aplaza únicamente la toma YOLO.
`./scripts/video_visualizers.sh preview` abre además un estudio YOLO y un
segundo RViz para inspección, pero no debe permanecer activo durante la toma:
duplica renderizado y reduce innecesariamente el margen de GPU.

## 2. Fronteras De Evidencia

El vídeo puede afirmar:

- interacción verbal local con `faster-whisper`;
- respuesta hablada local con Piper;
- parser determinista como primera capa;
- recuperación semántica opcional con el modelo local;
- Gemini configurado como recuperación posterior y acotada;
- candidato semántico sin autoridad de ejecución;
- reanálisis determinista, grafo HRI, affordances y supervisión;
- ejecución ROS 2 y Nav2 validada en simulación;
- cámaras renderizadas reales de Gazebo;
- inferencia YOLO26 real sobre la cámara orbital simulada;
- inventario espacial autoritativo procedente del manifiesto geométrico en
  simulación;
- interacciones visibles del proxy simulado del contrato D1;
- estado terminal correlacionado como fuente de éxito.

El vídeo no debe afirmar:

- navegación física validada del Go2;
- movimiento físico del Go2 durante esta demostración;
- manipulación física validada del D1-T;
- seguridad física certificada;
- detección 2D de YOLO convertida directamente en meta navegable;
- fusión cámara-LiDAR real ya validada;
- evaluación con usuarios ya completada;
- que las animaciones del brazo demuestran dinámica del D1 real.

Rótulo obligatorio para el brazo:

> Proxy simulado del contrato de manipulación de alto nivel. No constituye
> validación física del D1-T.

## 3. Auditoría Del Estado Actual

### 3.1 Host Y Capacidad De Grabación

| Elemento | Resultado auditado |
|---|---|
| Sistema | Ubuntu nativo, kernel `6.8.0-136-generic` |
| GPU | RTX 4060 Laptop, 8 GB, driver `595.84` |
| OpenGL | NVIDIA, renderizado directo operativo |
| Escritorio | X11, tres monitores; incluye panel 4K para inspección |
| Monitor principal | 2560x1440 a 180 Hz |
| Monitor auxiliar | 1920x1080 a 144 Hz |
| Disco libre | Aproximadamente 53 GB |
| OBS Studio | 30.2.3, perfil `TFG_Production` operativo |
| FFmpeg | Instalado, con H.264/HEVC NVENC y VAAPI |
| Audio | PulseAudio local disponible |

Durante `lab_discovery`, con Gazebo, RViz, gateway, YOLO y modelo local
preparado:

| Recurso | Medición |
|---|---:|
| RAM usada | 9.6-10.6 GiB de 14.9 GiB |
| VRAM usada | 3.36-3.50 GiB de 8.19 GiB |
| GPU | 37-42 % |
| Temperatura GPU | 53-58 C |
| `gzserver` | Aproximadamente 72 % de un núcleo |
| `gzclient` | Aproximadamente 48 % |
| RViz2 | Aproximadamente 36 % |
| YOLO | Aproximadamente 22 %, 1.34 GB RSS |

Conclusión: existe margen de VRAM suficiente para NVENC. El riesgo principal es
la carga de CPU y el ruido de aplicaciones ajenas, no la memoria de GPU.
Chrome, Discord y otras ventanas deben cerrarse antes de grabar.

La validación final del perfil de producción grabó una muestra H.264 de ocho
segundos a 2560x1440 y 60 FPS con tres pistas AAC. OBS confirmó NVENC CQP 20,
preset P5 y dos B-frames. Durante esa toma la GPU se mantuvo entre 65 y 76 % y
quedaron aproximadamente 3.1 GB de VRAM libres.

### 3.2 Arranque Y Cierre

- Centro de Control canónico: `http://127.0.0.1:8010/control`.
- `/demo` en el puerto 8010 es un alias del Centro de Control.
- El panel `/demo` del puerto 8000 pertenece al gateway técnico y no debe ser la
  vista principal del vídeo.
- Arranque medido de `lab_discovery`: aproximadamente 70 segundos hasta
  disponibilidad completa.
- El cierre solicitado desde el Centro de Control eliminó gateway, Gazebo,
  RViz, YOLO, Nav2 y procesos ROS sin residuos.
- Tras el cierre no quedaron abiertos los puertos 8000/8010 ni procesos del
  runtime.

Para herramientas ROS lanzadas manualmente fuera de los scripts:

```bash
source var/runtime.env
export ROS_DOMAIN_ID="$TFG_SIM_ROS_DOMAIN_ID"
export ROS_LOCALHOST_ONLY="$TFG_SIM_ROS_LOCALHOST_ONLY"
export CYCLONEDDS_URI="$TFG_SIM_CYCLONEDDS_URI"
```

Los launchers internos ya aplican estas variables. El bloque solo es necesario
para inspección manual desde otra terminal.

### 3.3 Centro De Control

La UI actual ya proporciona una base válida para el vídeo:

- modo y escenario;
- estado del stack y gateway;
- preparación y parada;
- entrada por micrófono y texto;
- frase reconocida;
- intención interpretada;
- acción actual;
- fase y progreso;
- respuestas;
- inventario y contexto;
- observabilidad y recuperación;
- acciones rápidas.

La tira superior de frase, intención, acción y progreso es útil para grabación.
La mejora futura no debe crear otra aplicación: debe añadir un modo de
presentación al Centro de Control existente.

### 3.4 Voz, Semántica Y Diálogo

Configuración real auditada:

- ASR: `faster-whisper small`, CUDA FP16, VAD, `beam_size=5`, precargado y sin
  descarga durante la demo.
- TTS: Piper local, voz `es_ES-davefx-medium`.
- Orden de recuperación: reglas, modelo local, Gemini.
- Modelo local: `tfg-semantic-hri-qwen3-1.7b-v8-final`, servido por Ollama en
  loopback y cargado.
- Gemini: configurado, con timeout y cuota acotados; no se consumió una llamada
  de prueba en esta auditoría.

Pruebas no actuantes ejecutadas:

| Entrada | Backend | Latencia | Resultado |
|---|---|---:|---|
| `robot, empuja la pelota naranja` | reglas | 15 ms internos | candidato `push_object` |
| `acorta un poco la distancia con el balon naranja para verlo mejor` | reglas | 40 ms internos | ayuda determinista a `approach_object` |
| `quiero una aproximacion al recipiente esmeralda` | modelo local | 1.95 s | botella verde, `approach`, esquema válido |
| `que objetos ves` | diálogo | 35 ms HTTP | inventario natural, sin ejecución |
| `acercate a la pelota` | diálogo | 38 ms HTTP | aclaración entre naranja y azul |

En todas estas peticiones:

- `may_publish_ros=false`;
- `may_call_task_manager=false`;
- `executed=false`;
- el runtime permaneció `idle`.

Esto permite mostrar con evidencia real:

> El modelo propone. El sistema determinista conserva la autoridad.

Hallazgo importante: no debe asociarse una frase a un backend por intuición.
Las ayudas deterministas absorben muchas paráfrasis. La UI debe mostrar el
backend que realmente respondió en cada toma.

### 3.5 Grafo Y Contrato De Acciones

- Grafo activo: `2026.07.proactive-assistant-graph-v4`.
- Contrato público activo:
  `2026.06.sim-real-lab-contract-v11`.
- La API viva expone 28 acciones públicas.
- El candidato semántico incluye intención, objeto, color, acción solicitada,
  riesgo, confianza, ambigüedad, texto canónico y restricciones.
- El frame de diálogo añade nodo del grafo, estado formal, requisito de
  percepción/movimiento/contacto y contrato de ejecución.
- El éxito solo debe presentarse cuando
  `/tfg/hri/action_state` alcanza `completed` para el identificador
  correlacionado.

Las familias semánticas visibles incluyen:

```text
report, scan, approach, inspect, take_snapshot, go_to_pose,
go_to_charging_station, push, press, grasp, return_home,
cancel, stop, emergency_abort_to_safe_zone
```

La simulación añade acciones de brazo/pinza, rutas guiadas, patrulla y
demostración según el escenario.

## 4. Inventario De Escenarios

| Escenario | Contenido principal | Comandos del grafo | Valor audiovisual |
|---|---|---:|---|
| `lab_basic` | 3 estaciones, pelota, botella, 1 obstáculo | 24 | Sanidad y tomas simples |
| `lab_discovery` | 3 estaciones, 12 objetos variados | 27 | Inventario, contexto y ambigüedad |
| `lab_interaction` | 4 estaciones, botella, pelota, caja, botón | 30 | Consecuencias visibles |
| `lab_obstacles` | laberinto, caja, 5 obstáculos | 20 | Navegación y recuperación |
| `lab_office` | 8 destinos, 4 objetos, 7 obstáculos | 38 | Escenario principal |
| `lab_semantic` | cobertura completa del grafo | 38 | Anexo semántico/técnico |
| `lab_stress` | 7 obstáculos y rutas guiadas | 22 | Anexo de robustez |

Selección recomendada para el vídeo principal:

1. `lab_discovery`: inventario, selección y aclaración.
2. `lab_office`: navegación e interacciones visibles.
3. `lab_obstacles`: bloqueo, parada y recuperación.

`lab_basic`, `lab_semantic`, `lab_interaction` y `lab_stress` quedan para
ensayos, sustituciones y anexo técnico. Así se evita repetir la misma acción
con otro color.

## 5. Auditoría De Cámaras

| Fuente | Tópico | Resolución/frecuencia | Uso |
|---|---|---|---|
| Orbital real de Gazebo | `/tfg/sim/orbital/image_raw` | 960x720, ~10 Hz | YOLO e inventario visual |
| Frontal real del Go2 | `/tfg/sim/go2_front/image_raw` | 640x360, ~10 Hz | inspección y foto dirigida |
| Frontal diagnóstica | `/tfg/sim_demo/front_camera/image_raw` | sintética | panel RViz `MOCK` |
| Externa diagnóstica | `/tfg/sim_demo/external_camera/image_raw` | sintética | panel RViz `MOCK` |
| Cámara libre de Gazebo | ventana de Gazebo | render interactivo | planos generales/detalle |

Las imágenes `sim_demo` no deben presentarse como cámaras físicas ni como las
fuentes RGB reales de Gazebo. Para el vídeo se deben priorizar los dos primeros
tópicos y la cámara libre.

## 6. Auditoría De YOLO26

### 6.1 Flujo Real

En la simulación auditada:

```text
/tfg/sim/orbital/image_raw
        |
        v
Yolo26PerceptionNode + perfil YOLOE-26s-seg de objetos del laboratorio
        |
        +--> /tfg/perception/yolo_inference/detections
        +--> /tfg/perception/yolo_inference/health
        +--> /tfg/perception/yolo_inference/annotated
```

Datos verificados:

- pesos locales preparados:
  `.deps/perception/yoloe-26s-seg-lab-prompts.pt`;
- SHA-256:
  `1470436c7e428d8b3ed84cc9bafe39f5eeeba6b2c8c6606c7b7643df1090eccd`;
- Ultralytics 8.4.92;
- PyTorch 2.13.0 con CUDA;
- RTX 4060 utilizada;
- entrada orbital renderizada real de Gazebo;
- resolución de inferencia aceptada: 640;
- clases promptadas para laboratorio, entre ellas botella verde, pelota
  naranja y pelota azul;
- inventario 2D e imagen anotada publicados y correlacionables con el frame
  orbital;
- estado operativo de observación 2D;
- sin autoridad para movimiento.

### 6.2 Resultado Actual

El perfil privado aceptado se evaluó sobre siete imágenes del laboratorio:

- recall de presencia global: 0,85;
- cobertura de las tres clases iniciales requeridas: 1,00;
- botella verde: 0,80;
- pelota naranja: 0,50;
- pelota azul: 1,00;
- rendimiento medido superior a 30 FPS a 640;
- `runtime_valid=true` y `quality_accepted=true`;
- `movement_authority=none`.

Además del benchmark offline, el gate vivo de simulación aprobó 83
comprobaciones con una detección real y correlación entre RGB, inventario,
health e imagen anotada. Ese PASS debe repetirse en la sesión de grabación
porque acredita el runtime actual, no cualquier ejecución futura.

El inventario espacial útil para navegar fue distinto:

- objetos del escenario seleccionado;
- fuente `simulated_orbital_camera_ground_truth`;
- posiciones, distancia, orientación y metas de aproximación procedentes del
  manifiesto geométrico;
- `yolo_inference=false` en la evidencia de autoridad espacial.

### 6.3 Mensaje Que Debe Mostrar El Vídeo

```text
YOLO: observación visual 2D y diagnóstico
                         !=
Catálogo geométrico: identidad espacial y meta navegable en simulación
```

La escena YOLO no debe ocultar esta diferencia. Hay dos opciones:

1. **Vídeo principal:** mostrar RGB orbital, `/tfg/perception/annotated`,
   inventario 2D y el indicador `movement_authority=none`.
2. **Anexo técnico:** mostrar las métricas por clase y explicar que el recall de
   pelota naranja es el límite más débil del perfil inicial.

No se debe dibujar una caja ficticia ni sincronizar una animación decorativa.

## 7. Auditoría De RViz2

El perfil actual `config/rviz/voice_nav2_sim_demo.rviz` contiene:

- mapa `/map`;
- estaciones y objetivo `/tfg/sim_demo/scene`;
- RobotModel y TF;
- LaserScan `/scan`;
- costmap global;
- plan global `/plan`;
- trayectoria `/tfg/sim_demo/trail`;
- panel Nav2;
- dos cámaras sintéticas etiquetadas `MOCK`.

También existen en el grafo vivo:

- costmap local;
- footprint global y local;
- plan local;
- objetivo;
- polígonos de parada y ralentización;
- odometría;
- estados HRI y de seguridad.

El perfil actual funciona, pero está saturado para una explicación audiovisual.
Tras aprobar este plan se deben preparar, sin sustituir el perfil técnico:

1. `video_navigation.rviz`: mapa, robot, objetivo, plan, costmaps y trayectoria.
2. `video_safety.rviz`: footprint, scan, polígonos, obstáculo y estado.
3. `video_perception.rviz`: objetos localizados y marcos estrictamente
   necesarios.

## 8. Auditoría Visual

### Gazebo

Fortalezas:

- Go2 visual y brazo proxy claramente reconocibles;
- objetos variados;
- acciones observables;
- ejecución estable a aproximadamente 63 FPS en la captura auditada.

Debilidades:

- los rayos azules del LiDAR dominan la escena;
- materiales y objetos son funcionales, pero esquemáticos;
- la vista general deja demasiado espacio vacío fuera del laboratorio;
- el panel lateral de Gazebo no aporta valor narrativo.

Decisión:

- ocultar el `visualize` del sensor en las tomas cinematográficas;
- mostrar el LaserScan en RViz cuando sea relevante;
- usar planos más bajos y cerrados;
- reservar la vista cenital para explicar distribución y navegación.

### RViz

Fortalezas:

- diferencia mapa, robot, objetos y zonas;
- permite explicar planificación y seguridad.

Debilidades:

- costmap magenta muy dominante;
- etiquetas superpuestas;
- cámaras `MOCK` pequeñas;
- paneles técnicos ocupan demasiado ancho.

Decisión:

- no grabar el perfil actual sin curación;
- utilizar RViz en paralelo con Gazebo solo durante navegación o seguridad.

## 9. Productos Audiovisuales

### 9.1 Vídeo Principal

- Duración objetivo: 8:45, tolerancia 8:00-10:00.
- Resolución: 2560x1440.
- Frecuencia: 60 FPS para Gazebo; exportación alternativa 30 FPS si el montaje
  incluye mucho texto.
- Formato maestro: MKV durante captura, remux posterior a MP4.
- Códec recomendado: NVENC H.264, CQP 18-22.
- Idioma: español.
- Subtítulos: español completo y pista `.srt` inglesa opcional.

### 9.2 Resumen

- 75-90 segundos.
- Sin explicación detallada de tópicos.
- Una orden natural, una aclaración, una navegación, una interacción y un
  bloqueo seguro.
- Cierre con límites de evidencia.

### 9.3 Anexo Técnico

- 12-15 minutos.
- Puede mostrar RViz, tópicos, YOLO actual, latencias y estados.
- Incluye errores controlados y la separación entre 2D y localización.
- No requiere ritmo cinematográfico constante.

## 10. Arquitectura De Escenas

No debe existir un mosaico permanente. Cada escena debe responder una pregunta.

| Escena | Pregunta | Composición |
|---|---|---|
| A | ¿Está preparado el sistema? | Centro de Control completo |
| B | ¿Qué oyó y entendió? | UI, tira HRI ampliada |
| C | ¿Qué propuso el modelo? | candidato semántico y validación |
| D | ¿Cómo cambió el diálogo? | transición compacta del grafo |
| E | ¿Qué ve visualmente? | orbital RGB, cajas e inventario |
| F | ¿Cómo navega? | Gazebo 65 %, RViz 35 % |
| G | ¿Qué consecuencia produjo? | Gazebo a pantalla completa |
| H | ¿Por qué se bloqueó? | UI + RViz de seguridad |
| I | ¿Cómo terminó? | UI con estado terminal y nueva orden |

Las visualizaciones C y D deben alimentarse de eventos reales. Nunca se mostrará
el razonamiento privado del modelo.

## 11. Guion Del Vídeo Principal

Los tiempos son de montaje. Las tomas se graban por separado.

### Escena 1 - Apertura Y Alcance - 0:00 a 0:25

**Imagen**

- Plano breve del Go2 simulado en `lab_office`.
- Corte al Centro de Control listo.
- Rótulo: `Interacción humano-robot por voz, validada en simulación`.

**Narración**

> Este trabajo estudia cómo transformar lenguaje cotidiano en interacciones
> robóticas estructuradas, observables y controladas. La voz inicia la
> petición, pero ningún modelo probabilístico conserva autoridad sobre el
> movimiento.

### Escena 2 - Preparación Del Sistema - 0:25 a 0:55

**Imagen**

- Centro de Control.
- `SIMULATION`, escenario y runtime visibles.
- Gateway, ASR, TTS, modelo local y ROS preparados.

**Narración**

> El Centro de Control inicia un entorno reproducible con ROS 2, Nav2, Gazebo,
> RViz, reconocimiento de voz, síntesis local y recuperación semántica. Antes
> de aceptar órdenes muestra qué componentes están realmente disponibles.

No se grabarán los 70 segundos de espera. Se utilizará un corte limpio entre
`preparing` y `ready`.

### Escena 3 - Consulta Sin Movimiento - 0:55 a 1:40

**Escenario**

`lab_discovery`.

**Orden real del usuario**

> Robot, ¿qué objetos ves?

**Respuesta esperada**

El sistema enumera objetos reales del inventario con posición relativa y
distancia, sin crear una tarea de movimiento.

**Imagen**

- indicador del micrófono;
- transcripción;
- frame `vision_read_only`;
- inventario;
- cámara orbital.

**Narración**

> El audio se transcribe localmente. Esta petición es una consulta: el grafo la
> resuelve sin publicar una orden de movimiento. La respuesta se construye
> desde el inventario vigente y vuelve al usuario mediante voz.

### Escena 4 - Paráfrasis Y Modelo Local - 1:40 a 2:35

**Orden real del usuario**

> Quiero una aproximación al recipiente esmeralda.

**Resultado auditado**

- backend `local_model`;
- objeto `discovery_bottle_green_1`;
- clase `bottle`;
- color `green`;
- acción propuesta `approach`;
- texto canónico `robot, acercate a la botella verde`;
- esquema válido;
- latencia aproximada 1.95 s;
- sin ejecución en el endpoint semántico.

**Imagen**

```text
Frase original
  -> contexto acotado
  -> candidato del modelo local
  -> esquema válido
  -> texto canónico
  -> reanálisis determinista
  -> decisión
```

**Narración**

> Cuando las reglas no resuelven por sí solas una formulación, el modelo local
> propone una estructura. Aquí relaciona recipiente esmeralda con botella
> verde. Esa propuesta todavía no es una orden: se valida, se convierte en
> texto canónico y vuelve a pasar por el sistema determinista.

### Escena 5 - Ambigüedad Y Contexto - 2:35 a 3:25

**Orden real del usuario**

> Acércate a la pelota.

**Respuesta esperada**

> Veo varias opciones: la pelota naranja y la pelota azul. Dime el color, el
> lado o el número.

**Reformulación**

> La naranja.

**Imagen**

```text
goal_selection
  -> multiple_matches
  -> clarifying_object
  -> referencia contextual
  -> objetivo concreto
```

**Narración**

> Comprender la acción no basta cuando existen varios objetivos. El diálogo
> conserva las alternativas, solicita una referencia y resuelve la respuesta
> dentro de la misma sesión, sin inventar una identidad.

### Escena 6 - Percepción Y Autoridad Espacial - 3:25 a 4:25

**Imagen**

- RGB orbital real;
- `/tfg/perception/yolo_inference/annotated` alimentada por las detecciones
  reales;
- lista 2D con clase y confianza;
- inventario geométrico espacial en una columna separada;
- mapa superior.

**Narración**

> YOLO26 procesa la cámara orbital renderizada y genera observaciones 2D. Una
> caja visual no es por sí sola una meta de navegación. En esta release de
> simulación, la posición autorizada procede del manifiesto geométrico del
> escenario. La interfaz debe distinguir observación, localización y objetivo
> admisible.

Antes de grabar esta escena debe pasar
`./scripts/video_preflight.sh --require-live-yolo --require-obs-live`. Si una
clase concreta no se detecta, no se repite hasta obtener una caja fortuita: se
elige otra de las clases aceptadas o se documenta el límite en el anexo.

### Escena 7 - Navegación Admitida - 4:25 a 5:35

**Escenario**

`lab_office`.

**Orden real**

> Acércate a la pelota naranja.

**Imagen**

- inicio en Centro de Control;
- corte a Gazebo + RViz;
- objetivo, plan, costmap y trayectoria;
- plano final del robot orientado al objeto;
- estado terminal correlacionado.

**Narración**

> Tras resolver un objeto localizado, el grafo comprueba su affordance, el
> supervisor evalúa la petición y TaskManager entrega el comando al runtime
> ROS 2. Gazebo muestra la consecuencia física simulada; RViz explica el
> objetivo, la planificación y la trayectoria. Solo el estado terminal
> correlacionado permite declarar la tarea completada.

### Escena 8 - Interacciones Visibles - 5:35 a 6:55

Grabar tres clips cortos, no una secuencia larga:

1. `Empuja suavemente la pelota naranja`.
2. `Pulsa el botón rojo`.
3. `Coge la botella verde` y después `deja la botella`.

**Imagen**

- Gazebo a pantalla completa;
- plano de detalle para contacto;
- brazo proxy extendido solo durante la acción;
- retorno a reposo;
- estado terminal breve en inserto.

**Narración**

> El mismo contrato produce consecuencias distintas según la affordance del
> objeto. Empujar, pulsar, agarrar y liberar requieren aproximación, estado
> espacial válido y una secuencia admitida. El brazo mostrado es un proxy
> simulado del contrato de alto nivel, no una validación física del D1-T.

### Escena 9 - Fallo Cerrado Y Recuperación - 6:55 a 8:00

**Escenario**

`lab_obstacles`.

**Casos**

1. `Empuja la botella verde` o una acción incompatible disponible en el
   escenario: bloqueo por affordance.
2. Durante una navegación: `Robot, para`.
3. Después: `Vuelve a casa`.
4. Finalmente: una nueva consulta o movimiento corto.

**Imagen**

- razón pública del bloqueo;
- frame sin `command_action`;
- RViz con obstáculo/footprint;
- prioridad de parada;
- limpieza del estado;
- nueva orden aceptada.

**Narración**

> Comprender una frase no implica autorizarla. Una affordance incompatible se
> bloquea antes de ROS. La parada prioritaria interrumpe una tarea activa y la
> recuperación devuelve el sistema a un estado utilizable. Una orden posterior
> demuestra que no quedó una tarea colgada.

### Escena 10 - Cierre - 8:00 a 8:45

**Imagen**

- montaje breve: voz, grafo, orbital, RViz, Gazebo, estado completado;
- límites de evidencia en pantalla;
- recreación con IA opcional, rotulada `Representación conceptual`.

**Narración**

> La contribución no es un modelo que controle el robot, sino una arquitectura
> HRI que conecta lenguaje natural, contexto y acciones sin ceder la autoridad
> de ejecución. La simulación valida el flujo completo y sus recuperaciones.
> La integración física del movimiento y del D1 permanece como una fase
> separada y explícitamente controlada.

## 12. Orden De Grabación Recomendado

El orden de producción debe minimizar reinicios, no seguir el montaje final.

1. Tomas de Centro de Control sin movimiento.
2. `lab_discovery`: inventario, paráfrasis local y ambigüedad.
3. `lab_office`: plano general, navegación, pelota, botón y botella.
4. `lab_obstacles`: bloqueo, parada y recuperación.
5. Tomas aisladas de RViz.
6. Cámara orbital y cámara frontal.
7. Planos de recurso de Gazebo.
8. Narración grabada después.
9. Títulos, subtítulos y recreaciones conceptuales.

Cada interacción se grabará al menos dos veces:

- toma funcional completa;
- toma visual de detalle.

## 13. Audio

Separar tres fuentes:

1. **Micrófono del operador:** órdenes reales.
2. **Audio del sistema:** Piper y sonidos de aplicación.
3. **Narración:** grabada posteriormente.

Reglas:

- no narrar encima de una orden ni de Piper;
- dejar 0.5-1 s de silencio antes y después de cada orden;
- normalizar narración alrededor de -16 LUFS;
- conservar picos por debajo de -1 dBTP;
- aplicar reducción de ruido únicamente al micrófono;
- identificar con subtítulos `USUARIO`, `ROBOT` y `NARRACIÓN`;
- no acelerar artificialmente la respuesta del sistema;
- se pueden recortar esperas de arranque mediante un corte declarado.

## 14. Configuración De Captura Propuesta

OBS es la recomendación para la fase de implementación porque permite:

- captura por ventana;
- escenas reutilizables;
- pistas de audio separadas;
- NVENC;
- grabación MKV segura;
- remux a MP4;
- atajos;
- transiciones discretas.

Configuración objetivo:

```text
Lienzo:              2560x1440
Salida:              2560x1440
FPS:                 60
Formato:             MKV
Codificador:         NVIDIA NVENC H.264
Control de tasa:     CQP
CQ:                  18-22
Keyframe:            2 s
Preset:              Quality/P5, sujeto a ensayo
Look-ahead:          desactivado
Psycho Visual Tuning:activado si no degrada Gazebo
Pistas:              micrófono / sistema / respaldo mezclado
```

El monitor 2560x1440 se dedica a Gazebo y RViz. El monitor 1920x1080 se reserva
para OBS, guion y control. El panel 4K queda disponible para previsualización o
material auxiliar. OBS usa fuentes por ventana y fuentes web locales de solo
lectura, nunca una captura indiscriminada del escritorio.

FFmpeg con NVENC queda como alternativa de emergencia para una toma de ventana
o región si OBS falla.

## 15. Escenas OBS Implementadas

1. `00_TITULO`
2. `01_CONTROL_CENTER`
3. `02_HRI_PIPELINE`
4. `03_SEMANTIC_CANDIDATE`
5. `04_GRAPH_TRANSITION`
6. `05_ORBITAL_YOLO`
7. `06_GAZEBO_FULL`
8. `07_GAZEBO_RVIZ`
9. `08_RVIZ_SAFETY`
10. `09_FRONT_CAMERA`
11. `10_LIMITS`
12. `11_LIVE_METRICS`
13. `12_YOLO_DIAGNOSTICS`
14. `13_TECH_QUAD`
15. `99_EMERGENCY_SLATE`

Transiciones: corte directo o fundido de 150-250 ms. No usar animaciones
decorativas largas.

La colección se reconstruye de forma idempotente y autenticada:

```bash
./scripts/video_visualizers.sh start
./scripts/video_obs_prepare.sh
./scripts/video_obs_scene.sh 01_CONTROL_CENTER
```

Las fuentes de cámara proceden de tópicos ROS vivos y el panel de métricas es
de solo lectura. El automatizador se conecta al WebSocket de OBS mediante
loopback y el plugin exige autenticación fuerte. La clave se conserva
únicamente en la configuración privada de OBS: no se imprime ni se versiona.

## 16. Adaptaciones Técnicas Propuestas

Las adaptaciones de captura y YOLO ya están implementadas. La evidencia
canónica de release debe renovarse después de fijar el commit definitivo; para
grabar ensayos o tomas actuales se conserva además evidencia viva por sesión.

### Prioridad P0 - Obligatorias Antes De Grabar

1. Ejecutar `video_preflight.sh --require-obs-live` antes de grabar y repetirlo
   con `--require-live-yolo --require-obs-live` tras levantar la percepción.
2. Registrar `HEAD`, rama y cambios del worktree en el manifiesto de la toma.
3. Ensayar la orden exacta y comprobar `action_state=completed` antes de grabar
   su toma definitiva.
4. Usar `video_navigation.rviz` o `video_safety.rviz` según la escena.
5. Confirmar que el escenario, cámara de Gazebo y objetivo están encuadrados.
6. Guardar el informe vivo YOLO generado junto al runtime cuando la toma
   incluya percepción.
7. Renovar la release canónica solo para la exportación final atribuida a un
   commit cerrado; el puntero privado actual no acredita el worktree presente.

### Prioridad P1 - Mejora De Comprensión

1. Tarjeta compacta:
   `estado anterior -> evento -> estado nuevo -> decisión`.
2. Tarjeta semántica:
   `frase -> backend -> candidato -> validación -> texto canónico -> admisión`.
3. Comparador visual entre observación 2D e inventario espacial.
4. Indicador grande de estado terminal correlacionado.

### Prioridad P2 - Opcionales

1. Subtítulos automáticos de ensayo, revisados manualmente.
2. Rótulos animados discretos.
3. Perfil RViz exclusivo de percepción.
4. Exportación automática de capturas y metadatos por toma.

## 17. Estructura Privada De Producción

Los originales no se versionarán. La estructura recomendada es:

```text
privado/video_tfg/
└── YYYYMMDD_nombre_sesion/
    ├── 00_manifest/
    ├── 01_preflight/
    ├── 02_raw_video/
    ├── 03_raw_audio/
    ├── 04_screenshots/
    ├── 05_logs/
    ├── 06_rosbags/
    ├── 07_project/
    ├── 08_exports/
    └── 99_discarded/
```

El manifiesto de cada toma debe registrar:

```yaml
take_id:
date:
git_commit:
branch:
scenario:
runtime:
target_mode: SIMULATION
command_spoken:
transcript:
semantic_backend:
intent:
object_id:
command_id:
terminal_state:
gazebo_camera:
rviz_profile:
obs_scene:
audio_tracks:
result: PASS|FAIL|RETAKE
notes:
```

Nunca se copiarán `.env`, claves, modelos privados o datos sensibles.

## 18. Preflight De Cada Sesión

### Sistema

- [ ] Git limpio o cambios descritos en el manifiesto.
- [ ] Commit anotado.
- [ ] Driver NVIDIA y NVML sin discrepancias.
- [ ] OpenGL directo operativo.
- [ ] Al menos 35 GB libres.
- [ ] Chrome, Discord y procesos de entrenamiento cerrados.
- [ ] Ollama con el modelo esperado cargado.
- [ ] Micrófono y salida de audio correctos.
- [ ] Ninguna clave visible en terminales o UI.

### Runtime

- [ ] Modo `SIMULATION`.
- [ ] Escenario correcto.
- [ ] Gateway activo.
- [ ] ASR offline preparado.
- [ ] Piper disponible.
- [ ] Reglas disponibles.
- [ ] Modelo local listo.
- [ ] Gemini sin cooldown si se va a grabar su escena opcional.
- [ ] Gazebo estable.
- [ ] RViz con perfil de vídeo.
- [ ] Cámara orbital a ~10 Hz.
- [ ] Cámara frontal a ~10 Hz.
- [ ] Perfil YOLOE local aceptado por `video_preflight.sh`.
- [ ] Si se graba YOLO,
      `video_preflight.sh --require-live-yolo --require-obs-live` en PASS.
- [ ] Dashboard de producción disponible en `127.0.0.1:8765`.
- [ ] `/tfg/perception/yolo_inference/annotated` visible y legible.
- [ ] Runtime en `idle`.
- [ ] Inventario fresco.

### Captura

- [ ] OBS graba MKV.
- [ ] NVENC seleccionado.
- [ ] Lienzo y salida a 2560x1440, 60 FPS.
- [ ] Micrófono en pista independiente.
- [ ] Audio del sistema en pista independiente.
- [ ] Prueba de diez segundos reproducida y escuchada.
- [ ] No aparecen notificaciones.
- [ ] Cursor oculto cuando no sea necesario.
- [ ] Ventanas sin terminales ni información privada.

## 19. Ensayos Y Criterios De Aceptación

### Ensayo 1 - Técnico

- Ejecutar cada orden sin grabar.
- Confirmar backend real.
- Confirmar respuesta esperada.
- Confirmar estado terminal.
- Guardar fallos y elegir una frase alternativa solo si preserva la intención.

### Ensayo 2 - Visual

- Ejecutar cada acción con cámara final.
- Verificar que el robot, objetivo y consecuencia están dentro del plano.
- Verificar que RViz aporta información y no repite Gazebo.
- Ajustar tiempos de corte, no la velocidad del runtime.

### Ensayo 3 - Audio

- Grabar todas las órdenes.
- Confirmar transcripción.
- Confirmar que Piper se entiende.
- Medir ruido y niveles.

### Ensayo 4 - Vestuario Completo

- Ejecutar el orden de grabación completo.
- Reiniciar entre escenarios.
- No buscar una toma continua perfecta.
- Marcar cada clip PASS/RETAKE.

Una toma es PASS solo si:

- la frase reconocida coincide razonablemente;
- backend e intención mostrados son reales;
- no se ejecuta antes de la admisión;
- Gazebo/RViz concuerdan con la UI;
- el estado terminal está correlacionado;
- la respuesta hablada no contradice el resultado;
- no se sobrestima la evidencia.

## 20. Recuperación Ante Fallos

| Fallo | Respuesta operativa |
|---|---|
| ASR transcribe mal | Repetir una vez; después cambiar de toma, no editar el texto |
| Modelo local tarda | Conservar latencia real o repetir tras precarga |
| Gemini entra en cooldown | Omitir escena cloud; nunca bloquear la sesión principal |
| Gazebo se congela | Parar desde Centro de Control, comprobar residuos y relanzar |
| RViz pierde TF | No grabar; reiniciar el escenario |
| YOLO clasifica mal | Mover la toma al anexo o desactivar escena principal |
| Acción no alcanza terminal | Marcar FAIL y reiniciar; no montar como éxito |
| Audio de Piper no se oye | Repetir la toma; no sustituirlo por texto sin declararlo |
| OBS falla | Detener runtime, validar MKV y usar FFmpeg solo para la retoma |
| Espacio bajo | Parar; mover originales antes de continuar |

## 21. Riesgos

| Riesgo | Probabilidad | Impacto | Mitigación |
|---|---:|---:|---|
| Saturación de CPU al grabar | Media | Alta | NVENC, cerrar apps, tomas separadas |
| Clasificación YOLO incorrecta | Alta actual | Alta | ajustar o presentar como límite |
| Evidencia de release desactualizada | Alta actual | Alta | certificar commit final |
| ASR afectado por ruido | Media | Media | micrófono dedicado y ensayo |
| Latencia local variable | Media | Media | precarga y dos tomas |
| Cloud no determinista/cuota | Media | Media | no depender de Gemini en el flujo principal |
| Saturación visual | Alta | Media | escenas específicas, no mosaico |
| Confusión entre mocks y sensores | Media | Alta | rótulos y tópicos reales |
| Confusión D1 simulado/real | Media | Alta | rótulo obligatorio |
| Pérdida de originales | Baja | Alta | MKV, estructura privada y copia |

## 22. Decisiones Autónomas Y Decisiones Del Usuario

### Decisiones Que Puede Ejecutar Codex Tras Aprobar El Plan

- scripts de preflight, sesión y manifiesto;
- perfiles RViz de vídeo;
- modo de presentación en la UI existente;
- visualización read-only del candidato y del grafo;
- overlay YOLO alimentado por eventos reales;
- presets de cámara y checklist;
- pruebas de regresión de las adaptaciones;
- estructura privada de evidencias;
- configuración OBS documentada.

### Recomendaciones Ya Adoptadas

- vídeo principal de 8-10 minutos;
- grabación por tomas;
- narración posterior;
- reglas y modelo local en el flujo principal;
- Gemini solo en una toma opcional;
- tres escenarios principales;
- 1440p60 con NVENC;
- límites visibles y D1 etiquetado como proxy.

### Decisiones Personales Del Usuario

1. Usar su propia voz o una voz externa para la narración.
2. Incluir o no recreaciones con IA en apertura/cierre.
3. Publicar solo la versión principal o también el anexo.
4. Añadir subtítulos ingleses.
5. Autorizar la fase posterior de adaptaciones P0/P1 y configuración OBS.

## 23. Criterio Para Pasar A Producción

La producción por tomas puede comenzar. OBS 30.2.3, NVENC, la colección
`Plan_Maestro_TFG`, los perfiles RViz y el observador YOLOE están disponibles.
La secuencia vigente es:

1. iniciar visualizadores y OBS con `video_visualizers.sh start` y
   `video_obs_prepare.sh`;
2. ejecutar el preflight con `--require-obs-live`;
3. levantar el escenario desde el Centro de Control;
4. ejecutar el preflight vivo para cualquier toma YOLO;
5. ensayar la orden y verificar su resultado terminal;
6. grabar dos tomas por acción;
7. conservar manifiesto, audio y evidencia viva;
8. renovar la release canónica al fijar el commit destinado a la exportación;
9. revisar, montar, exportar y archivar.

La escena YOLO ya puede formar parte del vídeo principal. Debe explicar
honestamente que detecta en 2D y que el catálogo geométrico conserva la
autoridad espacial en simulación.
